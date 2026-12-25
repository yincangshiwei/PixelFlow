"""DLSS 独占的输出帧。原图和重采样后的 Alpha 均只读。"""
from ctypes import byref, c_bool, c_char_p, c_size_t, c_ubyte, c_void_p


class UpscalePixelsMixin:
    def init_upscale(self):
        function = self.module.upscale_alpha
        function.argtypes = [c_void_p, c_char_p, c_size_t, c_bool]
        function.restype = c_bool

        # 所有 Alpha 码值，含透明像素的隐藏颜色、微透明和完全不透明。
        mask = bytes(range(256))
        for protect in (False, True):
            frame = bytearray(v for i in mask for v in (23 ^ i, 255 - i, i, 42))
            expected = frame.copy()
            expected[3::4] = mask
            if protect:
                expected[:4] = bytes(4)
            self.restore_upscale_alpha(frame, mask, protect)
            if frame != expected:
                raise ValueError("高清放大 Alpha 还原与基准不同")

    def restore_upscale_alpha(self, frame: bytearray, mask: bytes, protect: bool):
        if (type(frame) is not bytearray or type(mask) is not bytes
                or not mask or len(frame) != 4 * len(mask)):
            raise ValueError("需要独占的 RGBA 帧和同尺寸的 Alpha 字节")
        if not self.module.upscale_alpha(byref(c_ubyte.from_buffer(frame)), mask, len(mask), protect):
            raise RuntimeError("高清放大 Alpha 还原失败")
