"""实心主体的蒙版保护。只在抠图后、裁边前使用，不依赖模型环境。"""
from collections import deque

import numpy as np
from PIL import Image, ImageChops


def _enclosed(alpha: Image.Image, radius: int = 0) -> np.ndarray:
    """按八邻域标记外部背景，返回主体及封闭区域。按需向内收缩保护范围。"""
    from core.rust_pixels import bundled_pixels
    if alpha.mode == "L" and min(alpha.size) and (backend := bundled_pixels()) is not None:
        return backend.interior_mask(np.asarray(alpha), radius)
    # 外加一圈背景让四条边共享起点。按水平连续段填充，避免逐像素入队。
    # 0 是待访问背景，1 是轮廓屏障，2 是已到达的外部背景。
    rows = [bytearray(row) for row in np.pad(np.asarray(alpha) >= 128, 1)]
    width = alpha.width + 2
    queue = deque([(0, 0, width)])
    rows[0][:] = b"\x02" * width
    while queue:
        y, left, right = queue.popleft()
        for ny in (y - 1, y + 1):
            if not 0 <= ny < len(rows):
                continue
            row = rows[ny]
            start = max(0, left - 1)
            while (x := row.find(0, start, right + 1)) != -1:
                # 同一行的完整背景段一次标完，未访问段的两端必定是屏障或图边。
                lo = row.rfind(1, 0, x) + 1
                hi = row.find(1, x)
                if hi == -1:
                    hi = width
                row[lo:hi] = b"\x02" * (hi - lo)
                queue.append((ny, lo, hi))
                start = hi + 1
    inside = np.asarray(rows, dtype=np.uint8)[1:-1, 1:-1] != 2
    del rows
    # 保留轮廓附近的模型软边。按两个方向收缩，步长递增覆盖整个方形邻域。
    for axis in (inside, inside.T):
        reach = 0
        while reach < radius:
            step = min(reach + 1, radius - reach)
            previous = axis.copy()
            axis[step:] &= previous[:-step]
            axis[:-step] &= previous[step:]
            axis[:step] = axis[-step:] = False
            reach += step
    return inside


def _interior_mask(alpha: Image.Image) -> Image.Image:
    radius = min(12, max(1, round(min(alpha.size) * 0.005)))
    return Image.fromarray(_enclosed(alpha, radius))


def protect_interior(source: Image.Image, matted: Image.Image) -> Image.Image:
    """用原图恢复封闭轮廓内的颜色和透明度，保持输入及缓存的推理结果不变。"""
    if source.mode != "RGBA":
        source = source.convert("RGBA")
    mask = _interior_mask(matted.getchannel("A"))
    result = Image.composite(source, matted, mask)
    # 模型输入可能已铺白。透明素材的隐藏颜色不能因为抠图而重新出现。
    original_alpha = source.getchannel("A")
    if original_alpha.getextrema()[0] < 255:
        result.putalpha(ImageChops.darker(result.getchannel("A"), original_alpha))
    return result
