"""
透明图处理器 —— AI 抠图 + 裁剪透明边缘 + 画布主体布局（纯处理，无 UI）。

参数校验在 services.features.transparent_service.TransparentService。
"""
from __future__ import annotations

from PIL import Image

from core.base_processor import BaseProcessor
from core.matting.interior import protect_interior
from core.matting.trace import matting_context
from core.matting.smart import SmartPlan, finish_smart, prepare_smart
from core.image_processor import (
    trim_transparent,
    place_subject_on_canvas,
)
from core.matting.inference import (
    remove_background,
    remove_background_batch,
    recommend_matting_batch_size,
    ensure_matting_session_ready,
    MattingError,
)


def default_transparent_options() -> dict:
    return {
        "enable_matting": False,
        "matting_model": "ben2",
        "matting_refine": False,
        "matting_protect_interior": False,
        "matting_smart": True,
        "ben3_hypothesis": "auto",
        "keep_matting": False,
        "enable_trim": True,
        "alpha_threshold": 0,
        "enable_layout": False,
        "canvas_w": 3000,
        "canvas_h": 3000,
        "canvas_color": "#FFFFFF",
        "reserve_left_percent": 0,
        "reserve_right_percent": 0,
        "reserve_top_percent": 0,
        "reserve_bottom_percent": 0,
        "subject_percent": 80,
        "subject_position": "center",
        "detail_restore": "normal",
        "output_format": "png",
    }


def _hypothesis(options: dict) -> int | None:
    value = options.get("ben3_hypothesis", "auto")
    if options.get("matting_model") != "ben3" or value == "auto":
        return None
    if value not in ("0", "1", "2"):
        raise ValueError("BEN3 候选蒙版无效")
    return int(value)


def _guide(plan: SmartPlan | None, options: dict):
    if plan and options.get("matting_model") == "ben3" and _hypothesis(options) is None:
        return plan.guide
    return None


def _finish_mask(
    source: Image.Image, matted: Image.Image, options: dict, details: dict, plan: SmartPlan | None
) -> tuple[Image.Image, dict]:
    if options.get("matting_model") == "ben3":
        details["ben3_hypothesis"] = options.get("ben3_hypothesis", "auto")
    if plan:
        def retry():
            details["matting_batch"] = 1
            with matting_context(smart=True, original_px=[source.size], retry_original=True):
                return remove_background(source, model_id=details["matting_model"],
                                         refine_foreground=details["matting_refine"], hypothesis=_hypothesis(options))

        matted = finish_smart(source, matted, plan, details, retry)
        details["matting_size"] = matted.size
    if options.get("matting_protect_interior"):
        matted = protect_interior(source, matted)
        details["matting_protect_interior"] = True
    return matted, details


class TransparentImageProcessor(BaseProcessor):
    """透明图处理（纯处理，无 UI）。"""

    name = "透明图处理"
    description = "AI 抠图 → 去除透明边缘 → 按画布占比等比放置主体"
    icon = "✂"
    preset_id = "transparent_image"

    def default_options(self) -> dict:
        return default_transparent_options()

    def preferred_matting_batch_size(self, options: dict) -> int:
        """
        未启用抠图或开启边缘精炼时逐张处理，其他情况按推理会话建议确定批量大小。
        """
        if not options.get("enable_matting"):
            return 1
        if options.get("matting_refine"):
            return 1
        mid = options.get("matting_model", "ben2")
        try:
            info = ensure_matting_session_ready(mid)
            return int(info.get("recommend_batch") or 1)
        except Exception:
            return recommend_matting_batch_size(mid)

    @staticmethod
    def prepare_matting(source: Image.Image, options: dict) -> SmartPlan | None:
        """只执行 CPU 定位，可在上一批推理期间预取，每份计划只用于对应的一次推理。"""
        if options.get("enable_matting") and options.get("matting_smart"):
            return prepare_smart(source, refine=bool(options.get("matting_refine")))
        return None

    @staticmethod
    def trim_stage(img, options, details):
        """裁边结束后保留透明副本，下一步的画布只读入主体。"""
        if img.mode != "RGBA" or not (options.get("enable_trim") or options.get("enable_layout")):
            img = img.convert("RGBA")
        if options.get("enable_trim"):
            img, bbox = trim_transparent(img, options.get("alpha_threshold", 0))
            details.update(trim_bbox=bbox, trimmed_size=img.size)
        if options.get("keep_matting") and (options.get("enable_matting") or details.get("matting_model")):
            details["_matting_keep_img"] = img if options.get("enable_layout") else img.copy()
        return img, details

    @staticmethod
    def layout_stage(img, options, details):
        size = int(options["canvas_w"]), int(options["canvas_h"])
        img, layout_info = place_subject_on_canvas(
            img, size, subject_percent=int(options.get("subject_percent", 80)),
            canvas_color=options.get("canvas_color", "#FFFFFF"),
            detail_restore=str(options.get("detail_restore", "normal") or "normal"),
            reserve_left_percent=int(options.get("reserve_left_percent", 0)),
            reserve_right_percent=int(options.get("reserve_right_percent", 0)),
            reserve_top_percent=int(options.get("reserve_top_percent", 0)),
            reserve_bottom_percent=int(options.get("reserve_bottom_percent", 0)),
            subject_position=str(options.get("subject_position", "center") or "center"),
        )
        details.update(layout_info)
        return img, details

    def post_matting(self, img: Image.Image, options: dict, details: dict) -> tuple[Image.Image, dict]:
        """单张、预览和分步批处理复用同一组操作。"""
        img, details = self.trim_stage(img, options, details)
        if options.get("enable_layout"):
            return self.layout_stage(img, options, details)
        return img, details

    _post_matting = post_matting  # 兼容原有单图调用方

    @staticmethod
    def _matting_runtime_details(mid: str, refine: bool, batch_n: int) -> dict:
        """收集可写入日志的抠图运行信息（设备/路径/batch）。"""
        info = {
            "matting_model": mid,
            "matting_refine": refine,
            "matting_batch": max(1, int(batch_n)),
            "matting_path": "refine_rgba" if refine else "mask_prescale",
            "matting_device": "",
            "matting_vram_gb": 0.0,
        }
        try:
            st = ensure_matting_session_ready(mid, refresh=False)
            info["matting_device"] = str(st.get("device") or "")
            info["matting_vram_gb"] = float(st.get("vram_gb") or 0.0)
            if st.get("vram_free_bytes") is not None:
                info["matting_vram_free_bytes"] = st["vram_free_bytes"]
        except Exception:
            pass
        return info

    def process(self, img: Image.Image, options: dict) -> tuple[Image.Image, dict]:
        if options.get("enable_matting"):
            img, details = self._matting_one(img, options, self.prepare_matting(img, options), pipeline=False)
        else:
            details = {"original_size": img.size}
        return self.post_matting(img, options, details)

    def matting_many(
        self, images: list[Image.Image], options_list: list[dict],
        *, plans: list[SmartPlan | None] | None = None,
    ) -> list[tuple[Image.Image, dict]]:
        """
        仅执行 AI 抠图（不 trim/画布），供流水线后处理线程重叠使用。
        返回与输入等长的 (RGBA抠图结果, details) 列表。
        """
        if len(images) != len(options_list):
            raise ValueError("matting_many: images 与 options_list 长度不一致")
        if plans is not None and len(images) != len(plans):
            raise ValueError("matting_many: images 与 plans 长度不一致")
        if not images:
            return []
        if plans is None:
            plans = [self.prepare_matting(im, options) for im, options in zip(images, options_list)]

        def individually():
            return [self._matting_one(im, opts, plan)
                    for im, opts, plan in zip(images, options_list, plans, strict=True)]

        opt0 = options_list[0]
        enable = bool(opt0.get("enable_matting"))
        refine = bool(opt0.get("matting_refine", False))
        mid = opt0.get("matting_model", "ben2")
        hypothesis = _hypothesis(opt0)

        for o in options_list[1:]:
            if (
                bool(o.get("enable_matting")) != enable
                or bool(o.get("matting_refine", False)) != refine
                or (o.get("matting_model", "ben2") != mid)
                or _hypothesis(o) != hypothesis
            ):
                # 参数不一致：逐张仅抠图
                return individually()

        if not enable:
            out = []
            for im in images:
                rgba = im.convert("RGBA")
                out.append((rgba, {"original_size": im.size}))
            return out

        if refine or len(images) == 1:
            return individually()

        try:
            sizes = [1] * len(images)
            guides = [_guide(plan, options) for plan, options in zip(plans, options_list)]
            with matting_context(smart=[bool(opt.get("matting_smart")) for opt in options_list],
                                 original_px=[im.size for im in images]):
                matted = remove_background_batch(
                    [plan.image if plan else im for im, plan in zip(images, plans)],
                    model_id=mid,
                    refine_foreground=False,
                    batch_sizes=sizes,
                    hypothesis=hypothesis,
                    **({"guides": guides} if any(guides) else {}),
                )
        except (MattingError, InterruptedError):
            raise
        except Exception as e:
            raise MattingError(str(e)) from e

        runtime = self._matting_runtime_details(mid, False, len(images))
        runtime["matting_pipeline"] = True
        out: list[tuple[Image.Image, dict]] = []
        for im0, mimg, options, plan, size in zip(images, matted, options_list, plans, sizes, strict=True):
            details = {
                "original_size": im0.size,
                "matting_size": mimg.size,
            }
            details.update(runtime)
            details["matting_batch"] = size
            out.append(_finish_mask(im0, mimg, options, details, plan))
        return out

    def _matting_one(
        self, img: Image.Image, options: dict, plan: SmartPlan | None, *, pipeline: bool = True
    ) -> tuple[Image.Image, dict]:
        """单张仅抠图（或未开抠图时转 RGBA）。"""
        details = {"original_size": img.size}
        if not options.get("enable_matting"):
            return img.convert("RGBA"), details
        mid = options.get("matting_model", "ben2")
        refine = bool(options.get("matting_refine", False))
        try:
            guide = _guide(plan, options)
            with matting_context(smart=bool(options.get("matting_smart")), original_px=[img.size],
                                 review=plan.review if plan else ""):
                out = remove_background(
                    plan.image if plan else img, model_id=mid, refine_foreground=refine,
                    hypothesis=_hypothesis(options), **({"guide": guide} if guide else {}),
                )
            details.update(self._matting_runtime_details(mid, refine, 1))
            details["matting_size"] = out.size
            if pipeline:
                details["matting_pipeline"] = True
            return _finish_mask(img, out, options, details, plan)
        except (MattingError, InterruptedError):
            raise
        except Exception as e:
            raise MattingError(str(e)) from e

    def process_many(
        self, images: list[Image.Image], options_list: list[dict]
    ) -> list[tuple[Image.Image, dict]]:
        """
        micro-batch 入口：同批 options 的 AI 参数应一致。
        完整路径 = 抠图 + 后处理（无流水线时使用）。
        """
        if not images:
            return []
        if len(images) != len(options_list):
            raise ValueError("process_many: images 与 options_list 长度不一致")
        if len(images) == 1:
            return [self.process(images[0], options_list[0])]

        matted = self.matting_many(images, options_list)
        out: list[tuple[Image.Image, dict]] = []
        for (mimg, det), o in zip(matted, options_list):
            out.append(self.post_matting(mimg, o, dict(det)))
        return out
