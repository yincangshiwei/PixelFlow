"""基础处理的方向、裁剪和等比缩放。输入像素已按拍摄方向转正。"""
from __future__ import annotations

import numpy as np
from PIL import Image

from core.image_processor import resize_image


_ANCHORS = (
    "top_left", "top_center", "top_right",
    "middle_left", "center", "middle_right",
    "bottom_left", "bottom_center", "bottom_right",
)
_ROTATIONS = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}
_LIMIT = 99999
_CHOICES = {
    "rotate": (0, *_ROTATIONS),
    "crop_mode": ("ratio", "fixed", "auto", "manual"),
    "crop_anchor": _ANCHORS,
    "edge_color": ("auto", "black", "white"),
    "resize_mode": ("long", "short", "fit", "width", "height"),
}


def default_geometry() -> dict:
    return {
        "enable_rotate": False, "rotate": 0, "flip_h": False, "flip_v": False,
        "enable_crop": False, "crop_mode": "ratio", "crop_w": 1, "crop_h": 1,
        "crop_anchor": "center", "adapt_orientation": False, "crop_x": 0, "crop_y": 0,
        "edge_color": "auto", "edge_tolerance": 12,
        "enable_resize": False, "resize_mode": "long", "resize_w": 1200,
        "resize_h": 1200, "no_upscale": True,
    }


def normalize_geometry(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("方向、裁剪和尺寸参数必须是对象")
    p = default_geometry()
    for key, value in raw.items():
        if key not in p:
            raise ValueError(f"未知的几何参数：{key}")
        if type(value) is not type(p[key]):
            raise ValueError(f"几何参数类型错误：{key}")
        if key in _CHOICES and value not in _CHOICES[key]:
            raise ValueError(f"几何参数取值无效：{key}")
        p[key] = value
    for key in ("crop_w", "crop_h", "resize_w", "resize_h"):
        if not 1 <= p[key] <= _LIMIT:
            raise ValueError(f"{key} 应在 1~{_LIMIT}")
    for key in ("crop_x", "crop_y"):
        if not 0 <= p[key] <= _LIMIT:
            raise ValueError(f"{key} 应在 0~{_LIMIT}")
    if not 0 <= p["edge_tolerance"] <= 64:
        raise ValueError("edge_tolerance 应在 0~64")
    return p


def active_geometry(geometry: dict) -> bool:
    return bool(geometry.get("enable_crop") or geometry.get("enable_resize") or
                (geometry.get("enable_rotate") and
                 (geometry.get("rotate") or geometry.get("flip_h") or geometry.get("flip_v"))))


def _edge_strips(image: Image.Image, axis: int, reverse: bool, depth: int):
    """按边向内分段取像素，第一段小，普通无边照片只需检查最外侧。"""
    length, span = image.size[axis], image.size[1 - axis]
    start = 0
    while start < depth:
        end = min(depth, start + (max(1, 131072 // span) if start else 4))
        lo, hi = (length - end, length - start) if reverse else (start, end)
        box = (lo, 0, hi, span) if axis == 0 else (0, lo, span, hi)
        strip = image.crop(box)
        if strip.mode not in ("RGB", "RGBA"):
            strip = strip.convert("RGBA")
        pixels = np.asarray(strip)
        if axis == 0:
            pixels = pixels.swapaxes(0, 1)
        yield start, pixels[::-1] if reverse else pixels
        start = end


def _content_starts(image: Image.Image, axis: int, reverse: bool, width: int, base: np.ndarray) -> bool:
    # 切线内侧须连续出现横跨大部分边长的反差。允许 JPEG 在色块边界渗色一两行，
    # 仍将出现色差的第一行留在成片中，不越过字幕、阴影或逐渐变深的边缘。
    length, span = image.size[axis], image.size[1 - axis]
    count = min(4, length - width)
    lo = length - width - count if reverse else width
    box = (lo, 0, lo + count, span) if axis == 0 else (0, lo, span, lo + count)
    pixels = np.asarray(image.crop(box).convert("RGBA"))
    if axis == 0:
        pixels = pixels.swapaxes(0, 1)
    contrast = np.abs(pixels[:, :, :3] - base).max(axis=2) >= 16
    contrast &= pixels[:, :, 3] == 255
    visible = np.count_nonzero(contrast, axis=1) >= span * 0.7
    return bool(np.any(visible[:-1] & visible[1:]))


def _border(image: Image.Image, axis: int, reverse: bool, color: str, tolerance: int) -> int:
    # 不追进大面积底色。容差决定什么是黑/白，边带本身还必须均匀且完全不透明。
    # 一旦遇到局部文字、阴影、杂点或渐变，不能越过它们继续搜索更深的切线。
    limit = image.size[axis] // 4
    if not limit:
        return 0
    for start, pixels in _edge_strips(image, axis, reverse, limit + 1):
        if not start:
            r, g, b = map(int, pixels[0, 0, :3])
            if not ((color != "white" and max(r, g, b) <= tolerance) or
                    (color != "black" and min(r, g, b) >= 255 - tolerance)):
                return 0
            base = np.array([r, g, b], dtype=np.int16)
            margin = min(4, tolerance)
            low = np.maximum(base - margin, 0)
            high = np.minimum(base + margin, 255)
            if r <= tolerance:
                high = np.minimum(high, tolerance)
            else:
                low = np.maximum(low, 255 - tolerance)
        # 容差不能吞掉与底色只差一两个色阶的版权字或阴影。仅放行整行一致的轻微色偏，
        # 含 JPEG 色度上采样产生的奇偶列交替。局部纹理、灰阶变化均从此行起保留。
        period = 2 if pixels.shape[1] >= 16 else 1
        changed = np.zeros(len(pixels), dtype=bool)
        for i in range(3):
            channel = pixels[:, :, i]
            changed |= (channel[:, period:] != channel[:, :-period]).any(axis=1)
        first = pixels[:, :period, :3]
        changed |= ((first < low) | (first > high)).any(axis=(1, 2))
        neutral = (first[:, :, 0] == first[:, :, 1]) & (first[:, :, 1] == first[:, :, 2])
        changed |= (neutral & np.any(first != base, axis=2)).any(axis=1)
        if pixels.shape[2] == 4:
            changed |= pixels[:, :, 3].min(axis=1) != 255
        indexes = np.flatnonzero(changed)
        if indexes.size:
            width = start + int(indexes[0])
            return width if width and _content_starts(image, axis, reverse, width, base) else 0
    return 0


def _crop_box(image: Image.Image, p: dict) -> tuple[tuple[int, int, int, int], str]:
    w, h = image.size
    mode = p["crop_mode"]
    if mode == "auto":
        left, right, top, bottom = (
            _border(image, axis, reverse, p["edge_color"], p["edge_tolerance"])
            for axis in (0, 1) for reverse in (False, True)
        )
        if not (left or right or top or bottom):
            return (0, 0, w, h), "未检测到可靠的黑白边，已保留原画面，请复核"
        warning = "已裁去四周边带，可能包含商品留白或相框，请复核裁框" if left and right and top and bottom else ""
        return (left, top, w - left - right, h - top - bottom), warning

    cw, ch = p["crop_w"], p["crop_h"]
    if mode == "manual":
        x, y = p["crop_x"], p["crop_y"]
        if x >= w or y >= h:
            raise ValueError("手动裁框位于图片之外，请重新选择")
        warning = "手动裁框超出画面，已按图片边界裁剪" if x + cw > w or y + ch > h else ""
        return (x, y, min(cw, w - x), min(ch, h - y)), warning

    if p["adapt_orientation"] and (cw - ch) * (w - h) < 0:
        cw, ch = ch, cw
    warning = ""
    if mode == "ratio":
        if w * ch > h * cw:
            cw, ch = max(1, round(h * cw / ch)), h
        else:
            cw, ch = w, max(1, round(w * ch / cw))
    elif cw > w or ch > h:
        cw, ch = min(cw, w), min(ch, h)
        warning = "固定裁框大于图片，已限制在画面内"
    row, col = divmod(_ANCHORS.index(p["crop_anchor"]), 3)
    return ((w - cw) * col // 2, (h - ch) * row // 2, cw, ch), warning


def resize_dimensions(size: tuple[int, int], geometry: dict) -> tuple[int, int]:
    """计算裁剪后的实际目标，短边或单边放大时另一边可能远超指定值。"""
    if not geometry.get("enable_resize"):
        return size
    w, h = size
    tw, th = geometry["resize_w"], geometry["resize_h"]
    mode = geometry["resize_mode"]
    if mode == "fit":
        scale = min(tw / w, th / h)
    else:
        edge = {"long": max(w, h), "short": min(w, h), "width": w, "height": h}[mode]
        scale = (th if mode == "height" else tw) / edge
    if scale >= 1 and geometry["no_upscale"]:
        return size
    width, height = max(1, round(w * scale)), max(1, round(h * scale))
    if max(width, height) > _LIMIT or width * height > (Image.MAX_IMAGE_PIXELS or 89478485):
        raise ValueError("缩放结果超过安全尺寸，请减小目标尺寸或禁止放大")
    return width, height


def apply_geometry(img: Image.Image, geometry: dict) -> tuple[Image.Image, dict]:
    """不改写输入。裁框使用转向及翻转之后、缩放之前的像素坐标。"""
    p = normalize_geometry(geometry)
    if p["enable_rotate"]:
        if p["rotate"]:
            img = img.transpose(_ROTATIONS[p["rotate"]])
        if p["flip_h"]:
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if p["flip_v"]:
            img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    details = {"geometry_size": list(img.size), "geometry_box": [0, 0, *img.size]}
    if p["enable_crop"]:
        (x, y, w, h), warning = _crop_box(img, p)
        details["geometry_box"] = [x, y, w, h]
        if warning:
            details["warning"] = warning
        if (w, h) != img.size:
            img = img.crop((x, y, x + w, y + h))
    target = resize_dimensions(img.size, p)
    if target != img.size:
        # 已按比例计算并限制目标，避免再次取整。复用预乘 Alpha 和可选 Rust 路径。
        img = resize_image(img, target, mode="stretch")
    return img, details
