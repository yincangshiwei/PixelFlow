"""估计单项工作集。未知格式、RAW 和超出当前预算的图片独占执行。"""
from pathlib import Path

from PIL import Image

from .paths import io_path
from .output_commit import check_source
from .output_files import file_stamp

MIB = 1024**2


def _pixels(path, stamp, budget):
    if (Path(path).suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
            or not stamp or stamp[2] > min(budget//4, 64*MIB)):
        raise ValueError("独占处理")
    with Image.open(io_path(path), formats=("JPEG", "PNG", "BMP", "WEBP", "GIF", "TIFF")) as image:
        return image.width * image.height


def image_cost(target, budget, feature="", options=None):
    if budget <= 32*MIB:
        return budget
    options = options or {}
    try:
        check_source(target)
        if target.members:
            # 合并文档逐页排版，但编码器还会持有已嵌入的图片数据。
            if options.get("uniform_ratio_enabled") or len(target.members) > 128:
                return budget
            pixels = [_pixels(m.path, m.stamp, budget) for m in target.members]
            return min(budget, max(96*MIB, max(pixels)*32 + sum(pixels)*8))
        pixels = _pixels(target.source, target.source_stamp, budget)
        cost = pixels * 32
        if feature == "transparent_image":
            if options.get("enable_matting"):
                cost += pixels*16 + 24*MIB
            if options.get("enable_layout"):
                cost += options["canvas_w"]*options["canvas_h"]*24
        elif feature == "upscale":
            from core.upscale.engine_registry import DLSS5_SCALE_FACTOR
            engine = options["engine"]
            params = options["engines"][engine]
            if engine == "imagesr":
                scale = float(params["factor"])
            elif params.get("use_multi_pass"):
                scale = max(2., float(params["target_scale"])*1.5)
            else:
                scale = DLSS5_SCALE_FACTOR.get(params["scale_mode"], 3.)
            cost += int(pixels * scale**2 * 24)
        elif feature == "image_overlay":
            cost += max(32*MIB, pixels*16)
            for layer in options.get("elements", ()):
                if layer.get("visible") and layer.get("type") == "image":
                    path = layer["asset"]
                    cost += _pixels(path, file_stamp(path), budget)*12
        return min(budget, max(32*MIB, cost))
    except Exception:
        # 单项正式执行时按既有路径处理不支持或损坏的文件并记录具体错误。
        return budget
