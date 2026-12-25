"""透明图参数边界。沿用旧预设迁移规则，区分新工作区与旧版默认值。"""
from __future__ import annotations

import re

from PIL import Image

from core.image_processor import rgba_to_hex
from core.matting.model_registry import DEFAULT_MATTING_MODEL, get_model_info


def _color(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?", value):
        raise ValueError("颜色必须是 #RRGGBB 或 #RRGGBBAA")
    # 统一将不透明色写成六位，避免旧处理器将 #00FFFFFF 解释成 Qt ARGB。
    value = value.upper()
    return value[:7] if len(value) == 9 and value.endswith("FF") else value


def jpg_background(options: dict) -> str:
    """JPG 使用不透明画布的颜色，其余情况必须另行指定铺底色。"""
    if options.get("enable_layout"):
        # 桌面旧版可传未迁移的 Qt 色值，使用与画布合成器相同的解析规则。
        canvas = rgba_to_hex(options.get("canvas_color", "#FFFFFF"))
        if len(canvas) == 7:
            return canvas
    background = options.get("jpg_background")
    if background and len(color := _color(background)) == 7:
        return color
    raise ValueError("JPG 无法保留透明度，请启用不透明画布、明确指定 JPG 底色或选择 PNG")


def restore_matting_options(feature: str, raw: dict) -> dict:
    """旧预设、工作流和续跑清单缺少智能增强字段时，保留原蒙版效果。"""
    if feature == "transparent_image" and isinstance(raw, dict) and "matting_smart" not in raw:
        return dict(raw, matting_smart=False)
    return raw


def normalize_options(raw: dict, *, legacy: bool = False) -> dict:
    """拒绝无效消息，避免旧控件的容错逻辑静默改变导出参数。"""
    from services.features.transparent_service import TransparentService

    if not isinstance(raw, dict):
        raise ValueError("透明图参数必须是对象")
    service = TransparentService()
    fields = service.default_state()
    fields.update(enable_canvas=False, enable_resize=False, resize_w=800, resize_h=800,
                  jpg_background="")
    for key, value in raw.items():
        if key not in fields:
            raise ValueError(f"未知的透明图参数：{key}")
        if type(value) is not type(fields[key]):
            raise ValueError(f"透明图参数类型错误：{key}")
    if "subject_percent" in raw and not 1 <= raw["subject_percent"] <= 100:
        raise ValueError("subject_percent 应在 1~100")
    for key in ("resize_w", "resize_h"):
        if key in raw and not 1 <= raw[key] <= 99999:
            raise ValueError(f"{key} 应在 1~99999")
    if raw.get("detail_restore", "normal") not in ("normal", "subtle", "off"):
        raise ValueError("细节恢复参数无效")
    if not raw.get("output_format", "png").strip():
        raise ValueError("请指定输出格式")

    values = raw.copy()
    if not legacy and "enable_canvas" not in values:
        values.setdefault("enable_layout", True)
        # 旧版缺省模型保留 BEN2，新草稿与桌面模型列表的首项一致。
        values.setdefault("matting_model", DEFAULT_MATTING_MODEL)
    else:
        values.setdefault("matting_smart", False)
    if "canvas_color" in values:
        parse = rgba_to_hex if legacy else _color
        values["canvas_color"] = parse(values["canvas_color"])
    result = service.validate_and_normalize(values, strict=True)
    if not result.ok:
        raise ValueError("，".join(result.errors))
    options = result.value
    model = get_model_info(raw.get("matting_model", options["matting_model"]))
    if not model:
        raise ValueError("抠图模型无效")
    if not model.extra.get("supports_refine"):
        options["matting_refine"] = False
    # 与桌面草稿和预设保持相同结构。空串表示未指定，不隐式铺白底。
    options["jpg_background"] = ""
    if raw.get("jpg_background"):
        color = _color(raw["jpg_background"])
        if len(color) != 7:
            raise ValueError("JPG 底色必须不透明")
        options["jpg_background"] = color
    if options["output_format"] == "jpg":
        jpg_background(options)
    return options


def check_capabilities(options: dict, *, matting_available: bool = False) -> None:
    """仅在运行时检查，预设仍可携带尚未安装的模型。"""
    if options.get("enable_matting") and not matting_available:
        raise ValueError("当前服务尚未接入独立的 AI 抠图环境，请先关闭 AI 抠图")
    if options.get("enable_layout") and Image.MAX_IMAGE_PIXELS:
        pixels = options["canvas_w"] * options["canvas_h"]
        if pixels > Image.MAX_IMAGE_PIXELS:
            raise ValueError(
                f"画布超过当前图像处理的内存保护限制，请将总像素数降至 {Image.MAX_IMAGE_PIXELS} 以内"
            )
