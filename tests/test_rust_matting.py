"""无模型的蒙版和裁边对照。开发版可用 PF_DEV_PIXELS=1 运行真实像素库测试。"""
import os
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from core import image_processor as pixels, rust_pixels
from core.matting import interior
from core.rust_matting import MattingPixelsMixin


class MattingAdapterTests(unittest.TestCase):
    def test_reject_invalid_buffers_before_call(self):
        backend = MattingPixelsMixin()
        backend.module = Mock()
        plane = np.zeros((4, 6), dtype=np.uint8)
        for invalid in (plane[:0], plane.T, plane.astype(np.float32), plane[:, :, None]):
            with self.assertRaises(ValueError):
                backend.interior_mask(invalid, 1)
        with self.assertRaises(ValueError):
            backend.connected_edges(plane, 1, (0, 0, 7, 4))
        self.assertFalse(backend.module.mock_calls)

    def test_incomplete_native_results_are_rejected(self):
        backend = MattingPixelsMixin()
        backend.module = Mock()
        backend.module.matting_mask.return_value = False
        backend.module.matting_edges.return_value = 255
        with self.assertRaises(RuntimeError):
            backend.init_matting()
        with self.assertRaises(RuntimeError):
            backend.connected_edges(np.zeros((4, 4), dtype=np.uint8), 0, (1, 1, 3, 3))

    def test_trim_skips_native_search_without_a_weak_edge(self):
        image = Image.new("RGBA", (64, 50), (25, 5, 10, 8))
        image.paste("white", (15, 10, 49, 40))
        with patch.object(rust_pixels, "bundled_pixels") as load:
            pixels.trim_transparent(image)
            load.assert_not_called()


class MattingKernelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = rust_pixels.bundled_pixels()
        if cls.backend is None:
            if os.environ.get("PF_DEV_PIXELS") == "1":
                raise AssertionError("已指定开发像素库，但库未能加载")
            raise unittest.SkipTest("未启用本地像素库")

    def test_empty_and_overflow_dimensions_rejected(self):
        module = self.backend.module
        self.assertFalse(module.matting_mask(None, None, 0, 0, 0, 0))
        src = np.zeros(4, dtype=np.uint8)
        out = np.full_like(src, 255)
        self.assertFalse(module.matting_mask(src.ctypes.data, out.ctypes.data, 4, 2**63 + 2, 2, 1))
        self.assertEqual(out.tolist(), [255] * 4)

    def test_all_protection_radii_and_diagonal_opening(self):
        alpha = np.zeros((40, 49), dtype=np.uint8)
        alpha[2:-2, 2:-2] = 128
        alpha[5:-5, 5:-5] = 127
        for diagonal in (False, True):
            if diagonal:
                np.fill_diagonal(alpha, 0)
            with patch.object(rust_pixels, "bundled_pixels", return_value=None):
                enclosed = interior._enclosed(Image.fromarray(alpha))
            for radius in range(13):
                window = (2 * radius + 1,) * 2
                reference = np.lib.stride_tricks.sliding_window_view(np.pad(enclosed, radius), window)
                actual = self.backend.interior_mask(alpha, radius)
                np.testing.assert_array_equal(actual, reference.all(axis=(-2, -1)))
                with patch.object(rust_pixels, "bundled_pixels", return_value=None):
                    np.testing.assert_array_equal(actual, interior._enclosed(Image.fromarray(alpha), radius))

    def test_all_edges_match_the_python_search(self):
        rng = np.random.default_rng(420)
        values = np.array([0, 8, 9, 64, 65, 127, 128, 255], dtype=np.uint8)
        for threshold in (0, 8, 9, 63, 64, 65, 127, 254):
            for h, w in ((1, 1), (31, 1), (1, 18), (12, 19), (35, 41)):
                plane = rng.choice(values, size=(h, w))
                x, y = w // 4, h // 4
                area = np.s_[y:h-y, x:w-x]
                content = plane > max(threshold, 8)
                seeds = np.zeros_like(content)
                seeds[area] = plane[area] > max(threshold, 64)
                expected = {side for side in ("left", "right", "top", "bottom")
                            if pixels._edge_connects_to_seeds(content, seeds, side)}
                self.assertEqual(self.backend.connected_edges(plane, threshold, (x, y, w-x, h-y)), expected)

    def test_full_rgba_and_trim_bounds_match_without_mutating_inputs(self):
        rng = np.random.default_rng(97)
        for w, h in ((1, 12), (21, 1), (90, 65), (635, 513)):
            source = Image.fromarray(rng.integers(0, 256, (h, w, 4), dtype=np.uint8))
            matted = Image.new("RGBA", (w, h), (37, 4, 71, 0))
            draw = ImageDraw.Draw(matted)
            draw.rectangle((0, 0, w-1, h-1), outline=(30, 50, 90, 9))
            draw.rectangle((w//4, h//4, 3*w//4, 3*h//4), outline="white", width=3)
            draw.line((w//3, h//4, w//2, 0), fill=(233, 100, 50, 64))
            before = source.tobytes(), matted.tobytes()
            with patch.object(rust_pixels, "bundled_pixels", return_value=None):
                reference = interior.protect_interior(source, matted)
                crop, box = pixels.trim_transparent(matted)
            self.assertEqual(interior.protect_interior(source, matted).tobytes(), reference.tobytes())
            native_crop, native_box = pixels.trim_transparent(matted)
            self.assertEqual((native_box, native_crop.tobytes()), (box, crop.tobytes()))
            self.assertEqual(before, (source.tobytes(), matted.tobytes()))
