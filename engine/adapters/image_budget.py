"""估计单项工作集。未知格式、RAW 和超出当前预算的图片独占执行。"""
from math import prod
from pathlib import Path

from PIL import Image

from .paths import io_path
from .output_commit import check_source
from .output_files import file_stamp

MIB = 1024**2


def _dimensions(path, stamp, budget):
    if (Path(path).suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
            or not stamp or stamp[2] > min(budget//4, 64*MIB)):
        raise ValueError("独占处理")
    with Image.open(io_path(path), formats=("JPEG", "PNG", "BMP", "WEBP", "GIF", "TIFF")) as image:
        return image.size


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
            pixels = [prod(_dimensions(m.path, m.stamp, budget)) for m in target.members]
            return min(budget, max(96*MIB, max(pixels)*32 + sum(pixels)*8))
        dimensions = _dimensions(target.source, target.source_stamp, budget)
        pixels = prod(dimensions)
        cost = pixels * 32
        if feature == "basic_process" and (geo := options.get("geometry", {})).get("enable_resize"):
            # 多规格、裁剪和上下游会改变长宽比。放大时按所有目标中最大的边界计入预算。
            for size in (geo, *options.get("sizes", ())):
                mode = size["resize_mode"]
                if geo["no_upscale"]:
                    ceiling = pixels
                elif mode == "fit":
                    ceiling = size["resize_w"] * size["resize_h"]
                elif mode == "long":
                    ceiling = size["resize_w"] ** 2
                else:
                    ceiling = Image.MAX_IMAGE_PIXELS or 89478485
                cost = max(cost, pixels*32 + ceiling*24)
        elif feature == "transparent_image":
            if options.get("enable_matting"):
                cost += pixels*16 + 24*MIB
            if options.get("enable_layout"):
                cost += options["canvas_w"]*options["canvas_h"]*24
        elif feature == "upscale":
            from core.upscale.engine_registry import DLSS5_SCALE_FACTOR
            engine = options["engine"]
            params = options["engines"][engine]
            if engine == "imagesr":
                from core.upscale.imagesr_plan import buffer_bytes
                output = tuple(n * int(params["factor"]) for n in dimensions)
                cost = buffer_bytes(dimensions, output)
            else:
                scale = (max(2., float(params["target_scale"])*1.5) if params.get("use_multi_pass")
                         else DLSS5_SCALE_FACTOR.get(params["scale_mode"], 3.))
                cost += int(pixels * scale**2 * 24)
        elif feature == "image_overlay":
            cost += max(32*MIB, pixels*16)
            for layer in options.get("elements", ()):
                if layer.get("visible") and layer.get("type") == "image":
                    path = layer["asset"]
                    cost += prod(_dimensions(path, file_stamp(path), budget))*12
        return min(budget, max(32*MIB, cost))
    except Exception:
        # 单项正式执行时按既有路径处理不支持或损坏的文件并记录具体错误。
        return budget
