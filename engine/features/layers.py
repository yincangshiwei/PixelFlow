"""规范化按像素、厘米或百分比定位的图层，兼容旧预设。"""
import math
import re
from pathlib import Path

from core.image_processor import rgba_to_hex

POSITIONS = ("top_left", "top_center", "top_right", "middle_left", "center",
             "middle_right", "bottom_left", "bottom_center", "bottom_right")
ALIASES = {
    "font_size": "size", "font_size_pt": "size", "font_family": "fontFamily",
    "image_path": "asset", "path": "asset", "text": "content", "excel_file": "excelFile",
    "match_column": "matchColumn", "data_column": "dataColumn", "excel_row_start": "startRow",
    "layout_mode": "layoutMode", "offset_x": "offsetX", "offset_y": "offsetY",
    "box_width": "boxWidth", "box_height": "boxHeight", "box_width_unit": "boxUnit",
    "auto_wrap": "autoWrap", "auto_shrink": "autoShrink", "min_font_size": "minSize",
    "h_align": "align", "v_align": "vertical", "keep_inside": "keepInside",
    "keep_aspect": "keepRatio", "shrink_to_fit": "fit", "x_cm": "x", "y_cm": "y",
    "w_cm": "width", "h_cm": "height",
}
CHOICES = {
    "source": ("fixed", "filename", "excel"), "layoutMode": ("free", "percent", "anchor"),
    "align": ("left", "center", "right"), "vertical": ("center", "flex-start", "flex-end"),
    "boxUnit": ("percent", "px", "cm"), "anchor": POSITIONS, "placement": ("overlay", "reserved"),
}
RANGES = {
    "opacity": (0, 100), "size": (1, 200), "minSize": (1, 200),
    "width": (0.01, 99999), "height": (0.01, 99999), "margin": (0, 99999),
    "boxWidth": (0.01, 99999), "boxHeight": (0, 99999),
    "matchColumn": (1, 100), "dataColumn": (1, 100), "startRow": (1, 10000),
}


def normalize_layer(raw, page, fonts, legacy):
    if not isinstance(raw, dict) or raw.get("type") not in ("text", "image"):
        raise ValueError("图层必须为文字或图片")
    text = raw["type"] == "text"
    layer = {
        "type": raw["type"], "name": "文字" if text else "图片", "visible": True,
        "opacity": 100, "content": "", "source": "fixed", "asset": "", "fileName": "",
        "fontFamily": "Microsoft YaHei", "bold": not legacy, "color": "#173C38",
        "size": 24 if page or legacy else 140, "autoWrap": False, "autoShrink": True, "minSize": 8,
        "naturalText": False, "limitHeight": False,
        "align": "left" if legacy else "center", "vertical": "center",
        "boxWidth": 12 if page else 48, "boxHeight": 0, "boxUnit": "cm" if page else "percent",
        "width": 5 if page else 600, "height": 3 if page else 385, "keepRatio": True, "fit": True,
        "layoutMode": "free" if legacy else "anchor", "anchor": "bottom_center" if text else "top_left",
        "x": 0, "y": 0, "offsetX": 0, "offsetY": 0, "margin": .5 if page else 36,
        "keepInside": True, "placement": "overlay", "excelFile": "", "matchColumn": 1,
        "dataColumn": 2, "startRow": 2,
    }
    if legacy:
        # 按旧预设补齐缺省值。自由定位的像素图层不受文本框和画布边界限制，
        # 锚定图片按给定的宽高确定等比缩放范围。
        if page:
            layer.update(size=12, color="#000000", x=1 if text else 26, y=17 if text else .5,
                         keepRatio=False, fit=False, keepInside=False, naturalText=text)
        else:
            layer.update(anchor="center", margin=0, x=50 if text else 100, y=50 if text else 100,
                         width=200, height=200, boxWidth=80, color="#FFFFFF",
                         autoWrap=True, align="center")
    for key, value in raw.items():
        if legacy and key == "excel_col":
            continue  # 旧版另存了列字母，实际匹配使用 data_column。
        key = ALIASES.get(key, key) if legacy else key
        if key not in layer:
            raise ValueError(f"未知图层参数 {key}")
        if legacy and key == "anchor" and value in ("center_left", "center_right"):
            value = value.replace("center_", "middle_")
        if legacy and key == "vertical":
            value = {"top": "flex-start", "bottom": "flex-end"}.get(value, value)
        if legacy and key == "color":
            value = rgba_to_hex(value)
        if legacy and key in ("matchColumn", "dataColumn") and type(value) is int and value == 0:
            # 旧预设用 0 表示未选列，迁移时将匹配列和数据列分别恢复为 1 和 2。
            value = 1 if key == "matchColumn" else 2
        default = layer[key]
        if type(default) in (int, float):
            low, high = RANGES.get(key, (-99999, 99999))
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not low <= value <= high):
                raise ValueError(f"图层参数 {key} 应在 {low}–{high} 之间")
            if key in ("matchColumn", "dataColumn", "startRow", "opacity") and type(value) is not int:
                raise ValueError(f"图层参数 {key} 应为整数")
        elif type(value) is not type(default):
            raise ValueError(f"图层参数 {key} 类型不匹配")
        if isinstance(value, str) and (len(value) > 16384 or "\0" in value):
            raise ValueError(f"图层参数 {key} 过长或含无效字符")
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError(f"图层选项 {key} 无效")
        layer[key] = value
    if legacy and not page:
        if layer["layoutMode"] == "free":
            layer.update(keepInside=False, naturalText=text, keepRatio=False, fit=False)
        elif layer["layoutMode"] == "anchor" and not text:
            layer["limitHeight"] = layer["keepRatio"]
    if not re.fullmatch(r"#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?", layer["color"]):
        raise ValueError("图层颜色无效")
    if layer["asset"] and not layer["fileName"]:
        layer["fileName"] = Path(layer["asset"]).name
    if layer["fontFamily"] in fonts:
        layer["fontFamily"] = fonts[layer["fontFamily"]]
    return layer


def normalize_layers(raw, page=False, legacy=False):
    field = "overlay_layers" if page else "elements"
    layers = raw.get(field, [])
    fonts = raw.get("custom_fonts", {})
    if not isinstance(layers, list) or len(layers) > 100:
        raise ValueError("叠加图层应为列表，最多支持 100 个元素")
    if not isinstance(fonts, dict) or not all(isinstance(v, str) for v in fonts.values()):
        raise ValueError("自定义字体映射无效")
    return [normalize_layer(layer, page, fonts, legacy) for layer in layers]


def layer_resources(layers):
    for layer in layers:
        if not layer["visible"]:
            continue
        if layer["type"] == "image":
            yield layer["asset"]
        else:
            if layer["source"] == "excel":
                yield layer["excelFile"]
            if Path(layer["fontFamily"]).is_absolute():
                yield layer["fontFamily"]
