"""只为可独立编码的普通位图分配并行预算。未知格式、RAW 和超大图独占执行。"""
from pathlib import Path

from PIL import Image

from .paths import io_path
from .output_commit import check_source

MIB = 1024**2


def image_cost(target, budget):
    if (Path(target.source).suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp"}
            or not target.source_stamp or target.source_stamp[2] > min(budget//4, 64*MIB)):
        return budget
    try:
        check_source(target)
        with Image.open(io_path(target.source), formats=("JPEG", "PNG", "BMP")) as image:
            # 含解码、转正、色彩转换、Alpha 合成与编码中间数据。
            return min(budget, max(32*MIB, image.width * image.height * 32))
    except Exception:
        # 单项正式执行时按既有路径处理不支持或损坏的文件并记录具体错误。
        return budget
