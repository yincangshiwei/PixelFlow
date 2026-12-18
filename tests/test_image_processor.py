"""图像底层处理函数回归测试。"""
import unittest

from PIL import Image, ImageDraw

from core.image_processor import trim_transparent


class TrimTransparentTests(unittest.TestCase):
    @staticmethod
    def _rgba(size=(120, 100)):
        return Image.new("RGBA", size, (0, 0, 0, 0))

    def test_real_subject_on_top_does_not_keep_weak_right_edge_noise(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((20, 20, 69, 79), fill=(255, 255, 255, 255))
        draw.rectangle((45, 0, 49, 20), fill=(255, 255, 255, 255))
        draw.rectangle((70, 50, 119, 50), fill=(255, 255, 255, 1))

        cropped, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (20, 0, 71, 80))
        self.assertEqual(cropped.size, (51, 80))

    def test_each_noisy_edge_is_filtered_independently(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 20, 89, 79), fill=(255, 255, 255, 255))
        draw.rectangle((55, 0, 59, 20), fill=(255, 255, 255, 255))
        draw.rectangle((0, 50, 39, 50), fill=(255, 255, 255, 2))
        draw.rectangle((60, 80, 60, 99), fill=(255, 255, 255, 2))

        _, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (39, 0, 90, 81))

    def test_multiple_significant_subjects_are_preserved_with_edge_noise(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((10, 20, 29, 79), fill=(255, 255, 255, 255))
        draw.rectangle((70, 25, 89, 74), fill=(255, 255, 255, 255))
        draw.rectangle((90, 50, 119, 50), fill=(255, 255, 255, 1))

        _, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (10, 20, 91, 80))

    def test_connected_low_alpha_hair_reaching_edge_is_preserved(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 25, 89, 79), fill=(255, 255, 255, 255))
        draw.line((40, 50, 0, 20), fill=(255, 255, 255, 20), width=1)

        _, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (0, 20, 90, 80))

    def test_isolated_high_alpha_corner_speck_is_not_a_subject_seed(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 20, 89, 79), fill=(255, 255, 255, 255))
        draw.rectangle((0, 0, 1, 1), fill=(255, 255, 255, 67))

        _, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (40, 20, 90, 80))

    def test_substantial_trusted_edge_detail_survives_alpha_break(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 20, 89, 79), fill=(255, 255, 255, 255))
        draw.rectangle((50, 0, 54, 2), fill=(255, 255, 255, 100))
        draw.line((52, 3, 52, 19), fill=(255, 255, 255, 5), width=1)

        _, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (40, 0, 90, 80))

    def test_overlapping_projection_without_pixel_connection_is_filtered(self):
        img = self._rgba()
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 20, 89, 79), fill=(255, 255, 255, 255))
        draw.line((0, 10, 38, 10), fill=(255, 255, 255, 20), width=1)
        draw.line((38, 10, 38, 79), fill=(255, 255, 255, 20), width=1)

        _, bbox = trim_transparent(img, 0)

        self.assertEqual(bbox, (40, 20, 90, 80))

    def test_alpha_threshold_still_controls_content(self):
        img = self._rgba((50, 50))
        draw = ImageDraw.Draw(img)
        draw.rectangle((5, 5, 44, 44), fill=(255, 255, 255, 10))
        draw.rectangle((15, 15, 34, 34), fill=(255, 255, 255, 200))

        _, bbox = trim_transparent(img, 20)

        self.assertEqual(bbox, (15, 15, 35, 35))


if __name__ == "__main__":
    unittest.main()
