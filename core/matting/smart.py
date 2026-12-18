"""先在小图定位，再把模型蒙版放回原图。只用确定的色块修正模型遗漏。"""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor
from typing import Callable

import numpy as np
from PIL import Image, ImageChops, ImageFilter

from .inference import MattingGuide
from .interior import _enclosed

Box = tuple[int, int, int, int]
_ANALYSIS_EDGE = 512


def _runs(active: np.ndarray) -> np.ndarray:
    return np.flatnonzero(np.diff(active, prepend=False, append=False)).reshape(-1, 2)


def _footer(ink: np.ndarray, distance: np.ndarray) -> int | None:
    """只排除主体下方、隔着空白带、由多个小字形组成的细长行。"""
    height, width = ink.shape
    rows = _runs(ink.any(axis=1))
    if len(rows) < 2:
        return None
    top, end = rows[-1]
    h = end - top
    if top < height * .82 or h < 3 or h > height * .06 or top - rows[-2, 1] < max(3, h * .65):
        return None
    # 轮廓定位沿用淡色阈值，分字时去掉缩图产生的浅灰粘连。
    strip = distance[top:end]
    line = ink[top:end] & (strip >= np.percentile(strip[ink[top:end]], 90) * .45)
    strokes = _runs(line.any(axis=0))
    if len(strokes) < 4:
        return None
    span = strokes[-1, 1] - strokes[0, 0]
    # 防止长条或成排的小物体被当作文字。
    parts = _runs(line[h // 2])
    if (span < max(8 * h, width * .24) or len(parts) < 10
            or (parts[:, 1] - parts[:, 0]).max() > h * 1.3
            or line.sum() > ink[:top].sum() * .12):
        return None
    return int(top)


def _regions(mask: np.ndarray) -> list[Box]:
    """沿整行或整列的空隙拆开色块，只统计有一定面积的物体。"""
    regions = []
    pending = [(0, 0, mask.shape[1], mask.shape[0])]
    minimum = max(24, int(mask.sum() * .008))
    while pending:
        x, y, right, bottom = pending.pop()
        block = mask[y:bottom, x:right]
        if block.sum() < minimum:
            continue
        cols, rows = _runs(block.any(axis=0)), _runs(block.any(axis=1))
        if len(cols) > 1:
            pending.extend((x + int(a), y, x + int(b), bottom) for a, b in cols)
        elif len(rows) > 1:
            pending.extend((x, y + int(a), right, y + int(b)) for a, b in rows)
        else:
            regions.append((x + int(cols[0, 0]), y + int(rows[0, 0]),
                            x + int(cols[0, 1]), y + int(rows[0, 1])))
    return regions


def _inner(mask: np.ndarray, radius: int) -> np.ndarray:
    return np.asarray(Image.fromarray(mask.astype("uint8")).filter(ImageFilter.MinFilter(2 * radius + 1))) > 0


def _evidence(distance: np.ndarray, ink: np.ndarray, tolerance: int) -> np.ndarray:
    # 用清晰的颜色跳变围出实体，缓慢渐变的投影不应成为全不透明的主体。
    edge = np.maximum(np.abs(np.diff(distance, axis=0, prepend=distance[:1])),
                      np.abs(np.diff(distance, axis=1, prepend=distance[:, :1])))
    sharp = edge >= max(4, tolerance, min(20, np.percentile(distance[ink], 75) * .08))
    walls = Image.fromarray(sharp.astype("uint8") * 255).filter(ImageFilter.MaxFilter(3))
    solid = _enclosed(walls)
    # 在实心色块和确定背景之间保留未知带，原有抗锯齿和阴影由模型处理。
    proof = np.full(ink.shape, 128, dtype=np.uint8)
    # 同底色的封闭区可能是白色标签，也可能是真孔洞。让模型保留原判断，
    # 只将能从四周走到的平坦色块确认为外部背景。
    outside = ~_enclosed(Image.fromarray(ink.astype("uint8") * 255))
    proof[_inner(outside, 3)] = 0
    proof[_inner(ink & solid, 2)] = 255
    return proof


def _focus(ink: np.ndarray, footer: int | None) -> Box:
    height, width = ink.shape
    x, right = np.flatnonzero(ink.any(axis=0))[[0, -1]]
    y, bottom = np.flatnonzero(ink.any(axis=1))[[0, -1]]
    right, bottom = right + 1, bottom + 1
    side = max(right - x, bottom - y)
    mx = max(4, ceil((1.26 * side - (right - x)) / 2))
    my = max(4, ceil((1.26 * side - (bottom - y)) / 2))
    limit = height if footer is None else (bottom + footer) // 2
    box = (max(0, x - mx), max(0, y - my), min(width, right + mx), min(limit, bottom + my))
    if footer is None and (box[2] - box[0]) * (box[3] - box[1]) > width * height * .83:
        return 0, 0, width, height
    return tuple(map(int, box))


@dataclass
class SmartPlan:
    image: Image.Image
    box: Box
    guide: MattingGuide | None = None
    subjects: int = 0
    footer: bool = False
    contrast: bool = False
    review: str = ""

    def report(self, details: dict, restored: bool = False) -> None:
        manual = details.get("ben3_hypothesis", "auto")
        chosen = self.guide.chosen if self.guide else None
        native = self.guide.native if self.guide else None
        if manual != "auto":
            chosen = int(manual)
        details["matting_smart"] = {
            "mode": "original" if self.review else "guided", "bbox": self.box,
            "subjects": self.subjects, "footer": self.footer, "contrast": self.contrast,
            "native": native, "chosen": chosen, "review": bool(self.review), "restored": restored,
        }
        if self.review:
            details["matting_smart_note"] = f"{self.review}，沿用常规抠图，请复核"
            return
        notes = ["已定位多处主体" if self.subjects > 1 else "已定位主体"]
        if self.footer:
            notes.append("已排除底部独立区域")
        if self.contrast:
            notes.append("已增强浅色轮廓")
        if chosen is not None:
            notes.append(f"手选候选 {chosen}" if manual != "auto" else f"候选 {chosen}")
        if restored:
            notes.append("已补回主体色块")
        details["matting_smart_note"] = " · ".join(notes)


def prepare_smart(source: Image.Image, *, refine: bool = False) -> SmartPlan:
    """背景或主体不可靠时直接走原有推理。坐标只在此处从分析尺寸换算一次。"""
    w, h = source.size

    def original(reason):
        return SmartPlan(source, (0, 0, w, h), review=reason)

    if min(w, h) < 32 or max(w, h) > min(w, h) * 12:
        return original("画面过小或过窄")
    if "A" in source.getbands() and source.getchannel("A").getextrema()[0] < 255:
        return original("原图已有透明区域")
    scale = min(1., _ANALYSIS_EDGE / max(w, h))
    sw, sh = round(w * scale), round(h * scale)
    small = source.resize((sw, sh), Image.Resampling.BILINEAR, reducing_gap=3).convert("RGB")
    pixels = np.asarray(small, dtype=np.int16)
    rim = max(1, round(min(sw, sh) * .015))
    border = np.concatenate([pixels[:rim].reshape(-1, 3), pixels[-rim:].reshape(-1, 3),
                             pixels[:, :rim].reshape(-1, 3), pixels[:, -rim:].reshape(-1, 3)])
    bg = np.median(border, axis=0).astype(np.int16)
    noise = np.percentile(np.abs(border - bg).max(axis=1), 95)
    if noise > 10:
        return original("边缘背景不均匀")
    tolerance = max(5, int(noise * 2 + 3))
    distance = np.abs(pixels - bg).max(axis=2)
    ink = distance > tolerance
    if ink[[0, -1]].any() or ink[:, [0, -1]].any():
        return original("主体可能贴边")
    footer = _footer(ink, distance)
    if footer is not None:
        ink[footer:] = False
    if not .002 <= ink.mean() <= .86:
        return original("主体范围不明确")
    regions = _regions(ink)
    if not 1 <= len(regions) <= 6:
        return original("色块分布复杂")
    proof = _evidence(distance, ink, tolerance)
    # 无法确认为主体的零散小色块不主动补回。
    located = np.zeros_like(ink)
    for left, top, right, bottom in regions:
        located[top:bottom, left:right] = True
    proof[(proof == 255) & ~located] = 128
    if (proof == 255).sum() < max(24, ink.sum() * .32):
        return original("轮廓证据不足")
    x, y, r, b = _focus(ink, footer)
    box = (floor(x * w / sw), floor(y * h / sh), ceil(r * w / sw), ceil(b * h / sh))
    work = source if box == (0, 0, w, h) else source.crop(box)
    # BEN2 精炼会使用推理图颜色，不能对其预先改变对比度。
    contrast = not refine and np.percentile(distance[ink], 75) < 52
    if contrast:
        lut = np.arange(256) - bg[:, None].astype(np.int32)
        work = work.convert("RGB").point(np.clip(bg[:, None] + lut * 3, 0, 255).ravel().tolist())
    guide = MattingGuide(Image.fromarray(proof[y:b, x:r]))
    return SmartPlan(work, box, guide, len(regions), footer is not None, bool(contrast))


def finish_smart(source: Image.Image, prediction: Image.Image, plan: SmartPlan,
                 details: dict, retry: Callable[[], Image.Image]) -> Image.Image:
    """仅把 Alpha 映射回源图。对证据冲突的局部预测，用原图重新推理一次。"""
    if plan.guide is None:
        plan.report(details)
        if "A" in source.getbands() and source.getchannel("A").getextrema()[0] < 255:
            prediction = prediction.copy()
            prediction.putalpha(ImageChops.darker(source.getchannel("A"), prediction.getchannel("A")))
        return prediction

    guide = plan.guide.mask
    proof = np.asarray(guide)
    mask = prediction.getchannel("A")
    estimate = np.asarray(mask.resize(guide.size, Image.Resampling.BILINEAR))
    fg, bg = proof == 255, proof == 0
    if estimate[fg].mean() < 32 or (bg.any() and estimate[bg].mean() > 55):
        plan.review = "定位与模型判断冲突"
        plan.report(details)
        return retry() if plan.image is not source or plan.guide.chosen != plan.guide.native else prediction

    # 只给确定区域设上下界。未知带的模型 Alpha 原样保留。
    lower = guide.point([0] * 255 + [255]).resize(mask.size, Image.Resampling.BILINEAR)
    upper = guide.point([0] + [255] * 255).resize(mask.size, Image.Resampling.BILINEAR)
    mask = ImageChops.darker(ImageChops.lighter(mask, lower), upper)
    result = source.copy() if source.mode == "RGBA" else source.convert("RGBA")
    if details.get("matting_refine"):
        result.paste(prediction, plan.box)
    if mask.size != source.size:
        full = Image.new("L", source.size, 0)
        full.paste(mask, plan.box)
        mask = full
    result.putalpha(mask)
    plan.report(details, bool((estimate[fg] < 128).mean() > .005))
    return result
