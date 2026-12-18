"""裁边投影、连通判定与画布合成的像素一致性。"""
import unittest
from itertools import product
from unittest.mock import patch

import numpy as np
from PIL import Image

from core import image_processor as pixels


class TrimFastPaths(unittest.TestCase):
    def test_projection_gap_and_first_longest_tie(self):
        for flags in product((False, True), repeat=8):
            for gap in (1, 2, 4):
                runs = []
                for x, active in enumerate(flags):
                    if active:
                        if runs and x - runs[-1][1] - 1 <= gap:
                            runs[-1][1] = x
                        else:
                            runs.append([x, x])
                expected = None
                substantial = [r for r in runs if r[1] - r[0] >= 2]
                if substantial:
                    expected = substantial[0][0], substantial[-1][1]
                elif runs:
                    expected = tuple(max(runs, key=lambda r: r[1] - r[0]))
                data = np.asarray(flags)
                self.assertEqual(pixels._significant_run_span(data, gap), expected)
                self.assertEqual(pixels._has_substantial_edge_content(data, gap), bool(substantial))

    def test_no_visible_edge_uses_only_two_projections_and_preserves_hidden_rgb(self):
        img = Image.new("RGBA", (72, 48), (45, 46, 47, 0))
        img.paste((1, 2, 3, 12), (0, 0, 72, 1))
        img.paste((4, 5, 6, 18), (10, 15, 25, 30))
        img.paste((10, 12, 85, 225), (42, 8, 57, 36))
        with patch.object(pixels, "_edge_connects_to_seeds") as connected, \
                patch.object(pixels, "_significant_run_span", wraps=pixels._significant_run_span) as span:
            out, box = pixels.trim_transparent(img, 12)
        connected.assert_not_called()
        self.assertEqual(span.call_count, 2)
        self.assertEqual(box, (10, 8, 57, 36))
        self.assertEqual(out.tobytes(), img.crop(box).tobytes())

    def test_high_threshold_reuses_projections_without_keeping_isolated_specks(self):
        img = Image.new("RGBA", (80, 52), (112, 88, 32, 64))
        img.paste((4, 5, 6, 255), (20, 10, 60, 40))
        img.paste((4, 5, 6, 255), (0, 0, 2, 2))
        img.paste((4, 5, 6, 255), (59, 25, 80, 26))
        for threshold in (64, 65, 254):
            with patch.object(pixels, "_significant_run_span", wraps=pixels._significant_run_span) as span:
                _, box = pixels.trim_transparent(img, threshold)
            self.assertEqual(span.call_count, 2)
            self.assertEqual(box, (20, 10, 80, 40))

    def test_narrow_weak_and_empty_images(self):
        for dims in ((1, 1), (1, 127), (157, 1)):
            img = Image.new("RGBA", dims, (50, 100, 140, 8))
            out, box = pixels.trim_transparent(img, 7)
            self.assertEqual(box, (0, 0, *dims))
            self.assertEqual(out.tobytes(), img.tobytes())
            with self.assertRaisesRegex(ValueError, "图片内容为空"):
                pixels.trim_transparent(img, 8)


class CanvasFastPaths(unittest.TestCase):
    def test_every_alpha_on_transparent_partial_and_opaque_backgrounds(self):
        # 合成后的 Alpha 和 RGB 舍入均不得变化，包括完全透明处保留的背景色。
        x, y = np.indices((256, 256), dtype=np.uint8)
        source = Image.fromarray(np.dstack((x, y, 255 - x, y)))
        original = source.tobytes()
        for color, (size, pos) in product(("#11335500", "#22334470", "#AABBCC"),
                                          [((256, 256), (0, 0)), ((336, 256), (80, 0))]):
            expected = Image.new("RGBA", size, pixels.hex_to_rgba(color))
            expected.alpha_composite(source, dest=pos)
            result, info = pixels.place_subject_on_canvas(
                source, size, subject_percent=100, subject_position="middle_right", canvas_color=color,
            )
            self.assertEqual(result.tobytes(), expected.tobytes())
            self.assertEqual(info["paste_pos"], pos)
            self.assertEqual(info["layout_resample"], "copy")
            result.putpixel((0, 0), (0, 0, 0, 0))
            self.assertEqual(source.tobytes(), original)

    def test_opaque_and_empty_subjects_need_no_alpha_blending(self):
        for mode, value in (("RGBA", (30, 40, 50, 255)), ("RGBA", (30, 40, 50, 0)), ("RGB", (1, 2, 3))):
            source = Image.new(mode, (22, 30), value)
            original = source.tobytes()
            with patch.object(Image.Image, "alpha_composite", side_effect=AssertionError):
                result, _ = pixels.place_subject_on_canvas(
                    source, source.size, subject_percent=100, canvas_color="#11AA2200",
                )
            expected = source.convert("RGBA") if mode == "RGB" or value[-1] else Image.new(
                "RGBA", source.size, (17, 170, 34, 0))
            self.assertEqual(result.tobytes(), expected.tobytes())
            result.close()
            self.assertEqual(source.tobytes(), original)

    def test_resized_subject_keeps_premultiplied_path_and_fallback(self):
        source = Image.new("RGBA", (42, 24), (100, 200, 220, 0))
        source.paste((30, 40, 50, 155), (0, 0, 31, 24))
        with patch("core.rust_pixels.bundled_pixels", return_value=None):
            expected, info = pixels.place_subject_on_canvas(source, (21, 12), subject_percent=100)
            subject = pixels._resize_rgba_premultiplied(source, (21, 12), Image.Resampling.LANCZOS)
        with patch("core.rust_pixels.bundled_pixels") as backend:
            backend.return_value.resize.return_value = subject
            actual, details = pixels.place_subject_on_canvas(source, (21, 12), subject_percent=100)
        backend.return_value.resize.assert_called_once()
        self.assertEqual(expected.tobytes(), actual.tobytes())
        self.assertEqual(details, info)
