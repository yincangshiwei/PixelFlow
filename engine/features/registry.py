"""功能身份、规范化、资源快照、执行和预览入口。工作台与工作流共用。"""
import math
from copy import deepcopy
from threading import RLock
from core.processors.transparent_processor import TransparentImageProcessor
from dataclasses import replace
from functools import partial
from pathlib import Path

from core.metadata_utils import fields_for_format
from engine.features.documents import document_targets, normalize_document
from engine.features.basic import for_size
from engine.adapters.documents import save_document
from engine.adapters.pages import compose, page_size, raster
from engine.adapters.layers import overlay, text_warnings
from engine.adapters.memory import available_bytes
from engine.features.layers import layer_resources, normalize_layers
from engine.adapters.image_outputs import copy_renamed, save_processed, save_metadata, metadata_fields
from engine.adapters.output_commit import check_source
from engine.adapters.output_files import image_format, path_key
from engine.adapters.state import current_version
from engine.adapters.transparent import run_image, load_source, flatten_jpg, prepare_matting_device
from engine.application.output_plan import plan_outputs
from engine.domain.batch import Plan
from engine.features.transparent import normalize_options, check_capabilities
from services.features.catalog import build_feature_registry


def validate_keys(raw, template, prefix=""):
    if not isinstance(raw, dict):
        raise ValueError(f"{prefix}参数必须是对象")
    for key, value in raw.items():
        name = prefix + key
        if key not in template:
            raise ValueError(f"未知的参数 {name}")
        sample = template[key]
        if isinstance(sample, dict):
            validate_keys(value, sample, name + ".")
        elif isinstance(sample, float):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"参数 {name} 应为有限数")
        elif type(value) is not type(sample):
            raise ValueError(f"参数 {name} 类型不匹配")


def check_resources(versions):
    for path, expected in versions.items():
        if current_version(path) != expected:
            raise ValueError(f"外部资源已变化，请重新规划 {path}")


class Features:
    def __init__(self, runtime=None):
        self.catalog, self.services = build_feature_registry()
        self.runtime = runtime
        self.compute = RLock()
        self.enabled = {"transparent_image", "basic_process", "metadata_edit", "image_overlay", "img2doc", "upscale"}

    def describe(self):
        return [{
            "feature_id": f.id, "schema_version": f.preset_schema_version, "name": f.name,
            "input_kind": f.input_kind.value, "supports_resume": f.supports_resume,
            "available": f.id in self.enabled,
            "reason": "" if f.id in self.enabled else "功能暂不可用",
            "defaults": self.normalize(f.id, {}) if f.id in self.enabled else None,
        } for f in self.catalog]

    def normalizer(self, feature):
        return partial(self.normalize, feature)

    def normalize(self, feature, raw, *, legacy=False):
        if feature not in self.enabled:
            raise ValueError("当前功能不可用")
        if feature == "transparent_image":
            return normalize_options(raw, legacy=legacy)
        service = self.services[feature]
        template = service.default_state()
        if feature == "img2doc":
            return normalize_document(raw, legacy)
        if feature == "image_overlay":
            validate_keys({k: v for k, v in raw.items() if k != "custom_fonts"}, template)
            fmt = raw.get("output_format", "png").lower().strip() if isinstance(raw.get("output_format", "png"), str) else ""
            if legacy and fmt == "jpeg":
                fmt = "jpg"
            if fmt not in ("png", "jpg", "webp"):
                raise ValueError("图片叠加仅支持 PNG、JPG 或 WebP")
            return {"elements": normalize_layers(raw, legacy=legacy), "output_format": fmt}
        if feature == "upscale":
            from core.upscale.engine_registry import get_engine
            raw = deepcopy(raw)
            specs = get_engine("dlss5").params
            if legacy and "engines" not in raw:
                raw["engines"] = {"dlss5":{p.key:raw.pop(p.key) for p in specs if p.key in raw}}
            engines = raw.get("engines", {})
            if not isinstance(engines, dict) or not isinstance(engines.get("dlss5", {}), dict):
                raise ValueError("放大引擎参数结构无效")
            params = engines.get("dlss5", {})
            if "protect_alpha" in params:
                params["protect_transparent"] = params.pop("protect_alpha")
            for spec in specs:
                if spec.key in params and spec.choices and type(params[spec.key]) is int:
                    params[spec.key] = next((label for label, value in spec.choices
                                             if value == params[spec.key]), params[spec.key])
        validate_keys(raw, template)
        if feature == "metadata_edit":
            for conf in raw.get("fields", {}).values():
                for key, limit in (("match_column", 100), ("data_column", 100), ("excel_row_start", 10000)):
                    if not 1 <= conf.get(key, 1) <= limit:
                        raise ValueError(f"{key} 应在 1–{limit} 范围内")
        result = service.validate_and_normalize(raw, strict=True)
        if not result.ok:
            raise ValueError("，".join(result.errors))
        if feature == "upscale":
            params = result.value["engines"]["dlss5"]
            for spec in specs:
                if spec.choices and type(params[spec.key]) is int:
                    params[spec.key] = next(label for label, value in spec.choices if value == params[spec.key])
            params["protect_alpha"] = params.pop("protect_transparent")
        return result.value

    def resources(self, feature, options):
        required = set()
        if feature == "metadata_edit" and not options["clear_all"]:
            required.update(field["excel_file"] for field in options["fields"].values()
                            if field["enabled"] and field["source"] == "excel")
        if feature == "img2doc" and options["sort_mode"] == "excel_sort":
            required.add(options["excel_path"])
        required.update(layer_resources(options.get("elements", options.get("overlay_layers", []))))
        versions = {}
        for path in required:
            if not path or not Path(path).is_absolute() or not (tag := current_version(path)):
                raise ValueError(f"请检查引用的外部资源 {path}")
            versions[path] = tag
        return versions

    def preflight(self, feature, options):
        if feature == "transparent_image":
            if options["enable_matting"] and self.runtime:
                self.runtime.require_model(options["matting_model"])
            check_capabilities(options, matting_available=bool(self.runtime))
        if feature == "upscale":
            if not self.runtime:
                raise ValueError("需要放大运行时")
            self.runtime.require_upscale(options["engine"])
        if feature == "img2doc":
            limit = {"PPTX": 142.24, "DOCX": 55.87, "PDF": 200}[options["format"]]
            minimum = 2.54 if options["format"] == "PPTX" else 1
            if any(not minimum <= options[key] <= limit for key in ("width_cm", "height_cm")):
                raise ValueError(f"{options['format']} 页面尺寸需在 {minimum}–{limit} cm 之间")

    def format(self, feature, options):
        if feature == "metadata_edit":
            return options["target_format"] if options["enable_convert"] else ""
        if feature == "basic_process" and not options["enable_format"]:
            return ""
        return options["output_format"]

    def plan(self, feature, sources, policy, raw):
        overrides = {}
        if feature == "basic_process" and isinstance(raw, dict) and "crop_overrides" in raw:
            raw = raw.copy()
            overrides = raw.pop("crop_overrides")
            if not isinstance(overrides, dict):
                raise ValueError("逐图裁框与所选素材不匹配")
        options = self.normalize(feature, raw)
        if overrides and not options["geometry"]["enable_crop"]:
            raise ValueError("逐图修正需要开启裁剪")
        self.preflight(feature, options)
        resources = self.resources(feature, options)
        if feature == "img2doc":
            targets = document_targets(sources, policy, options)
        else:
            targets = plan_outputs(sources, policy, {**options, "_output_format": self.format(feature, options)},
                                   crop_overrides=overrides)
        runtime = self.runtime.snapshot(feature, options) if self.runtime else {}
        resources.update(runtime.get("files", {}))
        protected = {path_key(Path(path)) for path in resources}
        for t in targets:
            if any(path_key(Path(p)) in protected for p in (t.path, t.extra) if p):
                raise ValueError(f"目标与图层或数据源冲突 {t.path}")
            if feature == "metadata_edit" and not options["clear_all"]:
                for key, field in options["fields"].items():
                    if field["enabled"] and key not in fields_for_format(t.format):
                        raise ValueError(f"{t.format.upper()} 不支持元数据，请转换为 JPG / PNG 或关闭写入")
        if feature in ("image_overlay", "img2doc"):
            checked = []
            for target in targets:
                notes = list(target.warnings)
                labels = (m.label for m in target.members) if target.members else [target.source]
                notes.extend(text_warnings(options,labels))
                checked.append(replace(target, warnings=tuple(notes)))
            targets = tuple(checked)
        return Plan(feature, targets, options, policy, resources=resources, runtime=runtime)

    def validate_execution(self, plan):
        if self.runtime and (plan.feature_id == "upscale" or plan.options.get("enable_matting")):
            self.preflight(plan.feature_id, plan.options)
            if plan.runtime != self.runtime.snapshot(plan.feature_id, plan.options):
                raise ValueError("模型、权重、设备或放大后端已变化，请恢复原设置或重新开始")

    def transform(self, feature, image, options, filename, order, cancelled=lambda: False, *, capture=None):
        if feature == "metadata_edit":
            return image, {"fields": metadata_fields(options, filename)}
        if feature == "upscale":
            from core.matting.inference import shutdown_matting_workers
            from core.upscale.dlss5 import upscale_image
            from core.upscale import imagesr
            if options["engine"] == "imagesr":
                from core.upscale.dlss5 import shutdown_upscale_sessions
                from engine.adapters.imagesr import WEIGHT
                with self.compute:
                    shutdown_matting_workers()
                    shutdown_upscale_sessions()
                    model = self.runtime.imagesr
                    return imagesr.upscale(image, options["engines"]["imagesr"], model.python,
                                           model.model/WEIGHT, self.runtime.snapshot(feature, options), cancelled,
                                           output_format=options["output_format"],
                                           available_memory=available_bytes(fallback=None))
            params = deepcopy(options)
            engine = params["engines"]["dlss5"]
            engine["protect_transparent"] = engine.pop("protect_alpha")
            with self.compute:
                imagesr.shutdown()
                shutdown_matting_workers()
                return upscale_image(image, params, placeholder=self.runtime.settings["placeholder"])
        if feature == "image_overlay":
            return overlay(image, options, filename, capture)
        processor = self.services[feature].create_processor()
        return processor.process(image, {**options, "_current_image_path": filename, "_image_index": order-1})

    def render_page(self, page, options, cancelled, capture=None):
        notes = set()
        pics = compose(page.members, options, page.ratio, notes, cancelled)
        details = {"page": page.index, "warnings": sorted(notes),
                   "layer_boxes": [[p.layer_index, *p.box] for p in pics if p.layer_index is not None]}
        return raster(page_size(options), pics, capture), details, options["format"].lower()

    def render(self, cache, feature, image, key, options, order, cancelled=lambda: False, capture=None):
        """预览服务在命中缓存前已规范化并核对依赖。"""
        fmt, _ = image_format(self.format(feature, options), Path(key[0]))
        if feature == "transparent_image":
            with self.compute:
                if cancelled():
                    raise InterruptedError("已取消预览")
                if options["enable_matting"]:
                    prepare_matting_device(options)
                return (*cache.transparent(image, options, key), fmt)
        if feature == "upscale" and options["engine"] == "imagesr":
            # 批处理也使用同一把可重入锁。等待它时可以退出，无需中断批处理本身。
            while not self.compute.acquire(timeout=0.1):
                if cancelled():
                    raise InterruptedError("已取消 ImageSR 预览")
            try:
                if cancelled():
                    raise InterruptedError("已取消 ImageSR 预览")
                result, details = self.transform(feature, image.copy(), options, key[0], order, cancelled)
            finally:
                self.compute.release()
        else:
            # 基础处理和叠加仅读取输入像素，转换时自行生成新图。
            source = image if feature in ("basic_process", "image_overlay") else image.copy()
            result, details = self.transform(feature, source, options, key[0], order, capture=capture)
        if feature == "image_overlay":
            # 用实际排版后的像素框命中图层，空文字或缺行跳过的图层不占用鼠标区域。
            details["layer_boxes"] = []
            for layer in details["overlays"]:
                x, y = layer["position"]
                dx, dy = layer.get("ink_offset", (0, 0))
                details["layer_boxes"].append([layer["index"], x+dx, y+dy, *layer["box_size"]])
        if fmt in {"jpg", "bmp"} and result.mode != "RGB":
            result = flatten_jpg(result, "#FFFFFF")
        return result, details, fmt

    def process(self, feature, item, options, *, confirm_overwrite, cancelled, before_commit=None):
        check_source(item)
        controls = dict(confirm_overwrite=confirm_overwrite, cancelled=cancelled, before_commit=before_commit)
        if feature == "transparent_image":
            if options["enable_matting"]:
                self.preflight(feature, options)
                with self.compute:
                    prepare_matting_device(options)
                    return run_image(item, options, processor=TransparentImageProcessor(), **controls)
            return run_image(item, options, **controls)
        if feature == "img2doc":
            return save_document(item, options, **controls)
        if feature == "metadata_edit":
            return save_metadata(item, options, **controls)
        if feature == "basic_process":
            options = for_size(options, item.size_index, item.crop_box)
            if copied := copy_renamed(item, options, **controls):
                return copied
        with load_source(item.source) as source:
            if cancelled():
                raise InterruptedError("处理已取消")
            result, details = self.transform(feature, source, options, item.source, item.order, cancelled)
            return save_processed(result, item, options, details, **controls)
