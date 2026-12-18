"""可选的透明像素加速。正式程序只在冻结包内查找固定名称的库。"""
from ctypes import CDLL, c_bool, c_size_t, c_void_p
from functools import lru_cache
import logging
from pathlib import Path
import sys

import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def bundled_pixels():
    if sys.platform != "win32" or not getattr(sys,"frozen",False) or not hasattr(sys,"_MEIPASS"):
        return None
    path = Path(sys._MEIPASS) / "pixelflow_native" / "pixels.dll"
    log = logging.getLogger("engine.pixels")
    try:
        if not path.is_file() or path.resolve() != path:
            return None
        backend = RustPixels(path)
    except (OSError, AttributeError, ValueError, RuntimeError):
        log.warning("透明像素库未通过载入检查，使用 NumPy", exc_info=True)
        return None
    log.info("透明缩放已启用 Rust 预乘和反预乘")
    return backend


class RustPixels:
    def __init__(self, library):
        self.module = CDLL(str(Path(library).resolve(strict=True)))
        self.module.premultiply.argtypes = [c_void_p, c_void_p, c_size_t]
        self.module.unpremultiply.argtypes = [c_void_p, c_void_p, c_void_p, c_size_t]
        self.module.premultiply.restype = self.module.unpremultiply.restype = c_bool
        self.validate()

    def _premultiply(self, pixels):
        h, w, channels = pixels.shape
        if channels != 4 or pixels.dtype != np.uint8 or not pixels.flags.c_contiguous:
            raise ValueError("需要连续 RGBA 字节")
        result = np.empty((h,w,3), dtype=np.uint8)
        if not self.module.premultiply(pixels.ctypes.data, result.ctypes.data, h*w):
            raise RuntimeError("预乘失败")
        return result

    def _unpremultiply(self, rgb, mask):
        h, w, channels = rgb.shape
        if (channels != 3 or mask.shape != (h,w) or
                any(p.dtype != np.uint8 or not p.flags.c_contiguous for p in (rgb,mask))):
            raise ValueError("RGB 和 Alpha 必须为同尺寸连续字节")
        result = np.empty((h,w,4), dtype=np.uint8)
        if not self.module.unpremultiply(rgb.ctypes.data, mask.ctypes.data, result.ctypes.data, h*w):
            raise RuntimeError("反预乘失败")
        return result

    def validate(self):
        # 单通道码值与 Alpha 的 256 × 256 组合全覆盖，包括反预乘饱和。
        mask, value = np.indices((256,256), dtype=np.uint8)
        rgb = np.stack([value, 255-value, value], axis=2)
        rgba = np.dstack([rgb,mask])
        alpha = mask.astype(np.float32)[:,:,None]/255
        reference = (rgb*alpha).astype(np.uint8)
        if not np.array_equal(self._premultiply(rgba),reference):
            raise ValueError("预乘像素与基准不同")
        decoded = np.minimum(rgb/np.maximum(alpha,1e-6),255).astype(np.uint8)
        decoded[mask==0]=0
        if not np.array_equal(self._unpremultiply(rgb,mask),np.dstack([decoded,mask])):
            raise ValueError("反预乘像素与基准不同")

    def resize(self, source, alpha, size, resample):
        premul = Image.fromarray(self._premultiply(np.asarray(source)))
        color = np.asarray(premul.resize(size,resample))
        del premul
        mask = np.asarray(alpha.resize(size,resample))
        return Image.fromarray(self._unpremultiply(color,mask))
