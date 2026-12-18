"""
批量元数据编辑处理器（纯处理，无 UI）。

参数校验/规范化在 services.features.metadata_service.MetadataService。
"""
from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from PIL import Image

from core.base_processor import BaseProcessor, ProcessResult
from core.metadata_utils import (
    FIELD_KEYS,
    load_excel_lookup, resolve_field_value,
    write_image_metadata, normalize_keywords,
    fields_for_format,
    normalize_format_name,
)
from engine.application.output_plan import OutputPolicy, OutputSource, OutputTarget, plan_outputs


def default_metadata_options() -> dict:
    """出厂默认参数（MetadataService / 预设与此保持一致）。"""
    fields = {}
    col_hint = {"title": 2, "description": 3, "author": 4, "copyright": 5, "keywords": 6}
    for key in FIELD_KEYS:
        fields[key] = {
            "enabled": False,
            "source": "fixed",
            "value": "",
            "excel_file": "",
            "match_column": 1,
            "data_column": col_hint.get(key, 2),
            "excel_row_start": 2,
        }
    return {
        "clear_all": False,
        "enable_convert": True,
        "target_format": "jpg",
        "fields": fields,
    }


class MetadataProcessor(BaseProcessor):
    """批量编辑图片文件元数据 + 可选格式转换（纯处理，无 UI）。"""

    name = "元数据编辑"
    description = "批量修改图片标题、描述、作者、版权、标记，支持格式转换与 Excel 匹配"
    icon = "🏷"
    preset_id = "metadata_edit"

    @property
    def is_batch_processor(self) -> bool:
        return True

    def default_options(self) -> dict:
        return default_metadata_options()

    def process(self, img: Image.Image, options: dict) -> tuple[Image.Image, dict]:
        return img, {}

    @staticmethod
    def plan_image_outputs(sources, policy: OutputPolicy, options: dict) -> tuple[OutputTarget, ...]:
        # 批量编辑时每个输入对应独立目标。未启用转换时交给规划器按源格式处理。
        fmt = ""
        if options.get("enable_convert"):
            fmt = normalize_format_name(options.get("target_format")) or "jpg"
        return plan_outputs(sources, policy, {"_output_format": fmt})

    def process_batch(
        self,
        file_list: list[str],
        options: dict,
        output_dir: str,
        progress_callback=None,
        *,
        confirm_overwrite: bool = False,
    ) -> list[ProcessResult]:
        """先规划目标再写入。_overwrite 只选择输出模式，覆盖仍需单独确认。"""
        if not file_list:
            return []
        rel = options.get("_rel_path_map") or {}
        sources = [OutputSource(path, str(Path(path).absolute()), rel.get(path)) for path in file_list]
        policy = OutputPolicy(
            mode="overwrite" if options.get("_overwrite") else "custom",
            root_dir=str(Path(output_dir).absolute()), auto_subfolder=False,
        )
        return self.process_planned_batch(
            self.plan_image_outputs(sources, policy, options), options, progress_callback,
            confirm_overwrite=confirm_overwrite,
        )

    def process_planned_batch(
        self, targets: tuple[OutputTarget, ...], options: dict, progress_callback=None,
        *, confirm_overwrite: bool = False, cancelled: Callable[[], bool] | None = None,
    ) -> list[ProcessResult]:
        clear_all = bool(options.get("clear_all", False))
        enable_convert = bool(options.get("enable_convert", False))
        target_format = normalize_format_name(options.get("target_format", "")) or "jpg"
        field_confs = options.get("fields") or {}

        if enable_convert:
            allowed = set(fields_for_format(target_format))
        else:
            allowed = set(FIELD_KEYS)

        excel_maps: dict[str, dict[str, str]] = {}

        def _excel_key(conf: dict) -> str:
            return "|".join([
                conf.get("excel_file", ""),
                str(conf.get("match_column", 1)),
                str(conf.get("data_column", 2)),
                str(conf.get("excel_row_start", 2)),
            ])

        if not clear_all:
            for key in FIELD_KEYS:
                if key not in allowed:
                    continue
                conf = field_confs.get(key) or {}
                if not conf.get("enabled"):
                    continue
                if conf.get("source") != "excel":
                    continue
                ck = _excel_key(conf)
                if ck in excel_maps:
                    continue
                path = conf.get("excel_file", "")
                if not path or not os.path.exists(path):
                    excel_maps[ck] = {}
                    continue
                try:
                    excel_maps[ck] = load_excel_lookup(
                        path,
                        int(conf.get("match_column", 1)),
                        int(conf.get("data_column", 2)),
                        int(conf.get("excel_row_start", 2)),
                    )
                except Exception as e:
                    excel_maps[ck] = {}
                    if progress_callback:
                        progress_callback(0, len(targets), f"Excel 读取失败: {e}")

        results: list[ProcessResult] = []
        for i, target in enumerate(targets):
            if cancelled and cancelled():
                break
            fpath = target.source
            if progress_callback:
                progress_callback(i + 1, len(targets), Path(fpath).name)
            # 处理结果按条目标识关联输入，文件名与 Excel 匹配使用规划后的源路径。
            result = ProcessResult(input_path=target.entry_id)
            try:
                fields: dict[str, str] = {}
                if not clear_all:
                    for key in FIELD_KEYS:
                        if key not in allowed:
                            continue
                        conf = field_confs.get(key) or {}
                        if not conf.get("enabled"):
                            continue
                        source = conf.get("source", "fixed")
                        excel_map = None
                        if source == "excel":
                            excel_map = excel_maps.get(_excel_key(conf), {})
                        value = resolve_field_value(
                            source,
                            conf.get("value", ""),
                            fpath,
                            excel_map,
                        )
                        if key == "keywords":
                            value = normalize_keywords(value)
                        fields[key] = value

                details = write_image_metadata(
                    target.source,
                    target.path,
                    fields,
                    clear_all=clear_all,
                    target_format=target_format if enable_convert else None,
                    enable_convert=enable_convert,
                    target=target,
                    confirm_overwrite=confirm_overwrite,
                    cancelled=cancelled,
                )
                if target.warnings:
                    details["warning"] = "；".join(filter(None, [details.get("warning"), *target.warnings]))
                result.output_path = target.path
                result.success = True
                result.details = details
            except Exception as e:
                if isinstance(e, InterruptedError) and cancelled and cancelled():
                    break
                result.success = False
                result.error = str(e)

            results.append(result)

        return results
