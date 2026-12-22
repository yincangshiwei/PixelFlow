"""ImageSR 整图资源估算。批次调度使用头部尺寸，执行前用实际像素复查。"""
from math import prod

from PIL import Image

MIB = 1024**2


def _padded_pixels(output_size):
    return prod(max(1024, n) for n in output_size)


def buffer_bytes(source_size, output_size):
    # 每边至少补满一个推理块。计入输入转换、CPU 路径的浮点拼接、归一化和回读。
    # 此处仅估图像缓冲，模型与驱动的占用随设备和是否常驻变化。
    return 40*prod(source_size) + 64*_padded_pixels(output_size)


def check_output(source_size, output_size, output_format, available):
    limit = Image.MAX_IMAGE_PIXELS or 89478485
    if prod(output_size) > limit:
        raise ValueError(f"ImageSR 成品超过 {limit} 像素，请降低倍率或缩小原图")
    edge = {"webp": 16383, "jpg": 65500}.get(output_format)
    if edge and max(output_size) > edge:
        label = "WebP" if output_format == "webp" else "JPG"
        raise ValueError(f"ImageSR 的 {label} 单边最多 {edge} 像素，请改用 PNG 或降低倍率")
    if available is None:
        # 极窄图可能只有几百万像素，补满一个块后却要分配数十亿像素的张量。
        if _padded_pixels(output_size) > limit:
            raise ValueError("无法读取可用内存，ImageSR 补齐后的图像过大，请降低倍率或缩小原图")
        return
    buffers = buffer_bytes(source_size, output_size)
    if buffers + 512*MIB > available:
        needed = (buffers + MIB - 1) // MIB
        raise ValueError(f"ImageSR 图像缓冲预计需要 {needed} MiB，系统可用 {available//MIB} MiB，"
                         "需另留 512 MiB。请释放内存、降低倍率或缩小原图")
