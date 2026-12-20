"""基础处理按体积试压。沿用实际编码器参数，获选的码流直接用于预览或写出。"""
from bisect import bisect_left
from dataclasses import dataclass
from io import BytesIO
from math import isqrt

from PIL import Image

from core.image_processor import resize_image


def default_precision() -> dict:
    return {"min_quality": 10, "allow_shrink": False, "min_width": 1,
            "min_height": 1, "keep_smaller": False}


def normalize_precision(raw) -> dict:
    values = default_precision()
    if not isinstance(raw, dict) or raw.keys() - values.keys():
        raise ValueError("精准压缩参数无效")
    values.update(raw)
    for key, maximum in (("min_quality", 95), ("min_width", 99999), ("min_height", 99999)):
        if type(values[key]) is not int or not 1 <= values[key] <= maximum:
            raise ValueError(f"{key} 需为 1 至 {maximum} 的整数")
    for key in ("allow_shrink", "keep_smaller"):
        if type(values[key]) is not bool:
            raise ValueError(f"{key} 需为布尔值")
    return values


@dataclass
class _Trial:
    image: Image.Image
    quality: int
    data: BytesIO


def compress_to_limit(image, codec, kwargs, options, details, warnings, cancelled):
    """先保分辨率，再提高达标质量。允许缩小时仅从原图重采样，不逐轮叠加损失。"""
    settings = normalize_precision(options.get("precision", {}))
    minimum = settings["min_quality"]
    limit = details["target_bytes"] = options["target_size_kb"] * 1024
    longest = max(image.size)
    # Pillow 12.2.0 的 libjpeg 与 libwebp 对单边像素数另有限制，超过时首次编码就会失败。
    label, maximum = {"JPEG": ("JPG", 65500), "WEBP": ("WebP", 16383)}[codec]
    ceiling = min(longest, maximum)
    near = limit + max(16, limit // 50)

    def dimensions(edge):
        return tuple(max(1, round(side * edge / longest)) for side in image.size)

    def allowed(edge):
        width, height = dimensions(edge)
        return width >= settings["min_width"] and height >= settings["min_height"]

    if ceiling < longest:
        if not settings["allow_shrink"]:
            raise ValueError(f"{label} 单边最多 {maximum} 像素，请允许缩小或调整输出尺寸")
        if not allowed(ceiling):
            raise ValueError(f"{label} 单边最多 {maximum} 像素，等比缩小将低于设置的尺寸下限")
        details["shrink_attempted"] = details["shrunk"] = True

    def check():
        if cancelled():
            raise InterruptedError("已取消压缩")

    def encode(pixels, quality):
        check()
        data = BytesIO()
        pixels.save(data, codec, quality=quality, **kwargs)
        return _Trial(pixels, quality, data)

    def trial_size(edge, *, check_near=False):
        check()
        pixels = image if edge == longest else resize_image(image, dimensions(edge), mode="stretch")
        first = encode(pixels, minimum)
        # WebP 码率并非严格单调。决定是否缩小或放弃达标前，临界超限补测两档。
        if check_near and limit < first.data.tell() <= near:
            for quality in range(minimum + 1, min(95, minimum + 2) + 1):
                candidate = encode(pixels, quality)
                if candidate.data.tell() <= limit:
                    return candidate
        return first

    best = trial_size(ceiling, check_near=True)
    actual = best.data.tell()
    if actual > limit:
        if not settings["allow_shrink"]:
            warnings.append(f"质量降到 {minimum} 仍超过目标，实际 {actual} 字节，未允许缩小")
            return best
        # 使用取整后的两边判定下限。超长条图的短边可能在多个缩放比例下都是 1 像素。
        smallest = 1 + bisect_left(range(1, ceiling + 1), True, key=allowed)
        if smallest >= ceiling:
            warnings.append(f"已达尺寸下限，质量 {minimum} 仍超过目标，实际 {actual} 字节")
            return best
        details["shrink_attempted"] = True
        trial = trial_size(smallest, check_near=True)
        if trial.data.tell() > limit:
            # 例如 1 KB JPG 连文件头与 ICC 都容不下，避免交付一张仍超限的微缩图。
            if ceiling < longest:
                warnings.append(f"缩至尺寸下限仍超过目标，保留格式允许的最大尺寸，质量 {minimum}，实际 {actual} 字节")
            else:
                warnings.append(f"缩至尺寸下限仍超过目标，保留缩小前尺寸，质量 {minimum}，实际 {actual} 字节")
            return best
        best = trial
        lo, hi = smallest, ceiling
        # 先按面积估算，再以实测字节数修正。限制整图重采样次数，避免大图长时间试压。
        edge = max(lo + 1, min(hi - 1, isqrt(ceiling * ceiling * limit // actual)))
        for _ in range(7):
            if hi - lo <= max(1, lo // 100):
                break
            trial = trial_size(edge)
            if trial.data.tell() <= limit:
                lo, best = edge, trial
            else:
                hi = edge
            edge = (lo + hi) // 2
        del trial
        details["shrunk"] = True

    over = {}
    lo, hi = best.quality + 1, 95
    while lo <= hi:
        quality = hi if hi == 95 and best.data.tell() * 4 < limit else (lo + hi) // 2
        trial = encode(best.image, quality)
        if trial.data.tell() <= limit:
            best, lo = trial, quality + 1
        else:
            over[quality] = trial.data.tell()
            hi = quality - 1
    # 二分结束时下一档已试过。只在临界区复核再往上的两档，避免遍历所有质量。
    if over.get(best.quality + 1, near + 1) <= near:
        for quality in range(min(95, best.quality + 3), best.quality + 1, -1):
            if quality in over:
                continue
            trial = encode(best.image, quality)
            if trial.data.tell() <= limit:
                best = trial
                break
    return best
