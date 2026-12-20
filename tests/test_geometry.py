"""基础处理方向、裁框和缩放。样本含可区分四角的非方图及透明像素。"""
from io import BytesIO
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from core.geometry import active_geometry, apply_geometry, default_geometry, normalize_geometry
from core.image_processor import _resize_rgba_premultiplied
from engine.adapters.transparent import load_source


def corners(w=15, h=9):
    y, x = np.indices((h, w), dtype=np.uint8)
    return Image.fromarray(np.dstack((x, y, x + y, x * y)))


class GeometryOptions(unittest.TestCase):
    def test_disabled_preserves_old_pixels_and_parameters(self):
        image = corners()
        p = normalize_geometry({"rotate": 90, "flip_v": True, "crop_mode": "auto", "resize_w": 2})
        self.assertFalse(active_geometry(p))
        self.assertFalse(active_geometry({"enable_rotate": True}))
        self.assertTrue(active_geometry(dict(p, enable_rotate=True)))
        self.assertTrue(active_geometry({"enable_crop": True}))
        self.assertTrue(active_geometry({"enable_resize": True}))
        self.assertEqual(default_geometry(), normalize_geometry({}))
        out, details = apply_geometry(image, p)
        self.assertIs(out, image)
        self.assertEqual(details, {"geometry_size": [15, 9], "geometry_box": [0, 0, 15, 9]})

    def test_invalid_fields_including_inactive_settings(self):
        for bad in (None, [], {"unknown": 3}, {"enable_crop": 1}, {"rotate": False},
                    {"rotate": -90}, {"rotate": 45}, {"flip_h": "yes"}, {"crop_w": 0},
                    {"crop_h": 1.0}, {"crop_x": -1}, {"crop_y": 100000}, {"crop_mode": "face"},
                    {"resize_mode": "stretch"}, {"resize_w": 0}, {"resize_h": 100000},
                    {"crop_anchor": "far"}, {"edge_color": "green"}, {"edge_tolerance": 65},
                    {"edge_tolerance": -1}, {"no_upscale": None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_geometry(bad)

    def test_derived_size_limit_checked_before_allocation(self):
        img = corners(100, 2)
        with patch("core.geometry.resize_image", side_effect=AssertionError):
            for mode, value in (("short", 3000), ("height", 99999), ("long", 99999)):
                with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "安全尺寸"):
                    apply_geometry(img, dict(enable_resize=True, no_upscale=False, resize_mode=mode,
                                             resize_w=value, resize_h=value))


class GeometryOrientation(unittest.TestCase):
    def test_capture_orientation_then_clockwise_rotate_and_flip_reopen(self):
        source = corners()
        pixels = np.asarray(source)
        # 1–8 的预期结果直接从行列关系构造，独立于 Pillow 的 EXIF 处理。
        expected = [pixels, pixels[:, ::-1], pixels[::-1, ::-1], pixels[::-1],
                    pixels.swapaxes(0, 1), np.rot90(pixels, -1),
                    pixels.swapaxes(0, 1)[::-1, ::-1], np.rot90(pixels)]
        with TemporaryDirectory() as folder:
            path, saved = Path(folder) / "源.png", Path(folder) / "导出.png"
            for index, oriented in enumerate(expected, 1):
                exif = Image.Exif()
                exif[274] = index
                source.save(path, exif=exif)
                with self.subTest(index=index), load_source(path) as loaded:
                    np.testing.assert_array_equal(loaded, oriented)
                    result, _ = apply_geometry(loaded, dict(enable_rotate=True, rotate=90, flip_h=True))
                    result.save(saved)
                    with load_source(saved) as reopened:
                        np.testing.assert_array_equal(reopened, np.rot90(oriented, -1)[:, ::-1])
                    with Image.open(saved) as encoded:
                        self.assertEqual(encoded.getexif().get(274, 1), 1)

    def test_manual_crop_uses_display_coordinates_after_all_transforms(self):
        image = corners()
        data = np.asarray(image)
        for turns, horizontal, vertical in product(range(4), (False, True), (False, True)):
            with self.subTest(turns=turns, horizontal=horizontal, vertical=vertical):
                out, info = apply_geometry(image, dict(
                    enable_rotate=True, rotate=turns * 90, flip_h=horizontal, flip_v=vertical,
                    enable_crop=True, crop_mode="manual", crop_x=2, crop_y=3, crop_w=5, crop_h=4))
                expected = np.rot90(data, -turns)
                if horizontal:
                    expected = expected[:, ::-1]
                if vertical:
                    expected = expected[::-1]
                self.assertEqual(info["geometry_size"], [expected.shape[1], expected.shape[0]])
                self.assertEqual(info["geometry_box"], [2, 3, 5, 4])
                np.testing.assert_array_equal(out, expected[3:7, 2:7])
                np.testing.assert_array_equal(image, data)


class GeometryCrop(unittest.TestCase):
    def test_anchors_and_mixed_orientation(self):
        image = corners(17, 10)
        anchors = ("top_left", "top_center", "top_right", "middle_left", "center", "middle_right",
                   "bottom_left", "bottom_center", "bottom_right")
        for index, anchor in enumerate(anchors):
            with self.subTest(anchor=anchor):
                out, info = apply_geometry(image, dict(enable_crop=True, crop_mode="fixed",
                                                       crop_w=6, crop_h=4, crop_anchor=anchor))
                row, col = divmod(index, 3)
                x, y = [0, 5, 11][col], [0, 3, 6][row]
                np.testing.assert_array_equal(out, np.asarray(image)[y:y + 4, x:x + 6])
                self.assertEqual(info["geometry_box"], [x, y, 6, 4])
        for size, crop in (((20, 12), (18, 12)), ((12, 20), (12, 18))):
            options = dict(enable_crop=True, crop_w=3, crop_h=2, adapt_orientation=True)
            self.assertEqual(apply_geometry(corners(*size), options)[0].size, crop)
            fixed = dict(options, crop_mode="fixed")
            self.assertEqual(apply_geometry(corners(*size), fixed)[0].size, (3, 2) if size[0] == 20 else (2, 3))

    def test_clips_instead_of_padding_and_never_returns_empty(self):
        image = corners(6, 7)
        p = dict(enable_crop=True, crop_mode="fixed", crop_w=30, crop_h=2, crop_anchor="bottom_left")
        for opts, box in ((p, [0, 5, 6, 2]), (dict(p, crop_mode="manual", crop_x=5, crop_y=6), [5, 6, 1, 1])):
            out, info = apply_geometry(image, opts)
            self.assertEqual(info["geometry_box"], box)
            self.assertIn("warning", info)
            self.assertEqual(list(out.size), box[2:])
        with self.assertRaisesRegex(ValueError, "手动裁框"):
            apply_geometry(image, dict(p, crop_mode="manual", crop_y=7))
        self.assertEqual(apply_geometry(image, dict(p, crop_mode="ratio", crop_w=99999))[0].size, (6, 1))

    def test_black_white_borders_single_sided_asymmetric_and_across_chunks(self):
        for mode in ("RGB", "RGBA"):
            for fill, edge, expected in (("black", "auto", [0, 0, 1800, 820]),
                                         ("white", "white", [51, 43, 1682, 825]),
                                         ("#f5f5f5", "auto", [88, 0, 1712, 900])):
                with self.subTest(mode=mode, fill=fill):
                    image = Image.new(mode, (1800, 900), fill)
                    x, y, w, h = expected
                    image.paste("#7733bb", (x, y, x + w, y + h))
                    out, info = apply_geometry(image, dict(enable_crop=True, crop_mode="auto", edge_color=edge))
                    self.assertEqual(info["geometry_box"], expected)
                    self.assertEqual(out.size, (w, h))
                    if x and y and x + w < image.width and y + h < image.height:
                        self.assertIn("请复核裁框", info["warning"])
                    else:
                        self.assertNotIn("warning", info)

    def test_weak_text_and_subtle_shadows_are_not_blank_even_with_large_tolerance(self):
        for bg, ink in (("white", "#fbfbfb"), ("black", "#040404"),
                        ("white", "#fefefe"), ("black", "#030001")):
            for mark in ("text", "line", "shadow"):
                with self.subTest(bg=bg, ink=ink, mark=mark):
                    image = Image.new("RGB", (160, 100), bg)
                    draw = ImageDraw.Draw(image)
                    draw.rectangle((0, 20, 159, 99), fill="red")
                    if mark == "text":
                        draw.text((15, 2), "Copyright", fill=ink)
                    elif mark == "line":
                        draw.line((20, 4, 120, 4), fill=ink)
                    else:
                        draw.rectangle((10, 9, 148, 14), fill=ink)
                    for turn in (None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180,
                                 Image.Transpose.ROTATE_270):
                        src = image if turn is None else image.transpose(turn)
                        out, details = apply_geometry(src, dict(enable_crop=True, crop_mode="auto",
                                                                edge_tolerance=64))
                        self.assertEqual(out.tobytes(), src.tobytes())
                        self.assertIn("保留原画面", details["warning"])

    def test_ambiguous_four_sided_crop_always_warns(self):
        for shape in ("frame", "product"):
            with self.subTest(shape=shape):
                img = Image.new("RGBA", (160, 100), "white")
                draw = ImageDraw.Draw(img)
                if shape == "frame":
                    draw.rectangle((7, 7, 152, 92), outline="black", width=2)
                    expected = [7, 7, 146, 86]
                else:
                    draw.rounded_rectangle((12, 10, 147, 89), radius=4, fill="red")
                    expected = [12, 10, 136, 80]
                out, details = apply_geometry(img, dict(enable_crop=True, crop_mode="auto"))
                self.assertEqual(details["geometry_box"], expected)
                self.assertEqual(list(out.size), expected[2:])
                self.assertIn("商品留白或相框", details["warning"])
                self.assertIn("复核裁框", details["warning"])

    def test_tolerance_color_and_jpeg_color_bleeding(self):
        img = Image.new("RGB", (160, 100), (12, 12, 12))
        img.paste("#4856e7", (0, 16, 160, 84))
        options = dict(enable_crop=True, crop_mode="auto")
        self.assertEqual(apply_geometry(img, options)[0].size, (160, 68))
        for extra in ({"edge_color": "white"}, {"edge_tolerance": 11}):
            out, details = apply_geometry(img, {**options, **extra})
            self.assertEqual(out.size, img.size)
            self.assertIn("warning", details)
        img.paste("black", (0, 0, 160, 100))
        img.paste("green", (0, 16, 160, 84))
        stream = BytesIO()
        img.save(stream, format="JPEG", quality=90)
        with Image.open(stream) as jpeg:
            _, details = apply_geometry(jpeg, options)
            left, top, width, height = details["geometry_box"]
            self.assertEqual((left, width), (0, 160))
            self.assertIn(top, (14, 15, 16))
            self.assertIn(top + height, (84, 85, 86))

    def test_ambiguous_background_text_noise_transparency_and_empty(self):
        for label in ("logo", "shadow", "caption", "noise", "transparent", "white", "black", "frame"):
            with self.subTest(label=label):
                img = Image.new("RGBA", (160, 100), "black" if label == "black" else "white")
                draw = ImageDraw.Draw(img)
                if label == "logo":
                    draw.ellipse((20, 10, 130, 91), fill="red")
                elif label == "frame":
                    draw.rectangle((7, 7, 152, 92), outline="black")
                elif label not in ("white", "black"):
                    img.paste("red", (0, 20, 160, 100))
                    if label == "caption":
                        draw.text((25, 1), "Copyright", fill="#f8f8f8")
                    elif label == "noise":
                        img.putpixel((5, 7), (0, 0, 0, 255))
                    elif label == "transparent":
                        img.putpixel((100, 3), (255, 255, 255, 0))
                    else:
                        draw.rectangle((50, 10, 110, 19), fill="#f6f6f6")
                out, info = apply_geometry(img, dict(enable_crop=True, crop_mode="auto"))
                self.assertIn("warning", info)
                self.assertEqual(out.tobytes(), img.tobytes())


class GeometryResize(unittest.TestCase):
    def test_resize_modes_and_small_image_policy(self):
        for mode, expected in (("long", (24, 12)), ("short", (48, 24)), ("fit", (16, 8)),
                               ("width", (24, 12)), ("height", (16, 8))):
            p = dict(enable_resize=True, resize_mode=mode, resize_w=24, resize_h=8)
            with self.subTest(mode=mode):
                self.assertEqual(apply_geometry(corners(64, 32), p)[0].size, expected)
                self.assertEqual(apply_geometry(corners(10, 5), p)[0].size, (10, 5))
                self.assertEqual(apply_geometry(corners(10, 5), dict(p, no_upscale=False))[0].size, expected)
        opts = dict(enable_resize=True, resize_w=4, enable_crop=True, crop_w=2, crop_h=1)
        self.assertEqual(apply_geometry(corners(9, 16), opts)[0].size, (4, 2))

    def test_partial_alpha_resizing_with_and_without_native_backend(self):
        src = Image.new("RGBA", (48, 32), (255, 0, 0, 0))
        src.paste((0, 0, 185, 127), (0, 0, 21, 32))
        opts = dict(enable_resize=True, resize_w=12)
        with patch("core.rust_pixels.bundled_pixels", return_value=None):
            expected, info = apply_geometry(src, opts)
            # 原生库只负责预乘、缩放及反预乘，细节恢复仍由共用 Python 路径完成。
            resized = _resize_rgba_premultiplied(src, (12, 8), Image.Resampling.BOX)
        self.assertEqual(expected.getchannel("R").getextrema(), (0, 0))
        self.assertEqual(expected.getchannel("A").getextrema()[0], 0)
        self.assertGreater(expected.getchannel("A").getextrema()[1], 100)
        with patch("core.rust_pixels.bundled_pixels") as library:
            library.return_value.resize.return_value = resized
            actual, details = apply_geometry(src, opts)
            library.return_value.resize.assert_called_once()
        self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual(details, info)
