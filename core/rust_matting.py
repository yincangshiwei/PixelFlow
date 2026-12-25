"""单通道蒙版和裁边的原生接口。库的选择、加载与回退由 rust_pixels 统一管理。"""
from ctypes import c_bool, c_size_t, c_uint8, c_void_p

import numpy as np


def _buffers(alpha):
    if (not isinstance(alpha, np.ndarray) or alpha.ndim != 2 or not alpha.size or alpha.dtype != np.uint8
            or not alpha.flags.c_contiguous):
        raise ValueError("需要非空、连续的单通道 Alpha 字节")
    h, w = alpha.shape
    dst = np.empty_like(alpha)
    return dst, (alpha.ctypes.data_as(c_void_p), dst.ctypes.data_as(c_void_p), alpha.size, w, h)


class MattingPixelsMixin:
    def init_matting(self):
        args = [c_void_p, c_void_p, c_size_t, c_size_t, c_size_t]
        self.module.matting_mask.argtypes = args + [c_size_t]
        self.module.matting_mask.restype = c_bool
        self.module.matting_edges.argtypes = args + [c_size_t] * 5
        self.module.matting_edges.restype = c_uint8

        # 检查封闭孔、对角开口、轮廓收缩及弱连接的严格阈值。
        alpha = np.zeros((7, 7), dtype=np.uint8)
        alpha[1:6, 1:6] = 128
        alpha[2:5, 2:5] = 127
        expected = np.zeros_like(alpha, dtype=bool)
        expected[2:5, 2:5] = True
        if not np.array_equal(self.interior_mask(alpha, 1), expected):
            raise ValueError("内部保护蒙版与基准不同")
        alpha[1, 1] = 0
        if self.interior_mask(alpha, 0)[3, 3]:
            raise ValueError("对角开口识别错误")
        alpha.fill(0)
        alpha[3, :3] = 9
        alpha[3, 3] = 65
        alpha[3, 4:] = 8
        if self.connected_edges(alpha, 0, (3, 3, 4, 4)) != {"left"}:
            raise ValueError("裁边连通判定与基准不同")

    def interior_mask(self, alpha, radius):
        dst, args = _buffers(alpha)
        if not 0 <= radius <= 12:
            raise ValueError("内部保护半径无效")
        if not self.module.matting_mask(*args, radius):
            raise RuntimeError("生成内部保护蒙版失败")
        return dst.view(np.bool_)

    def connected_edges(self, alpha, threshold, box):
        _scratch, args = _buffers(alpha)
        x0, y0, x1, y1 = box
        if not (0 <= threshold < 255 and 0 <= x0 < x1 <= alpha.shape[1] and 0 <= y0 < y1 <= alpha.shape[0]):
            raise ValueError("透明裁边的阈值或主体区域无效")
        bits = self.module.matting_edges(*args, threshold, x0, y0, x1, y1)
        if bits > 15:
            raise RuntimeError("判断边缘连通性失败")
        return {name for i, name in enumerate(("left", "right", "top", "bottom")) if bits & (1 << i)}
