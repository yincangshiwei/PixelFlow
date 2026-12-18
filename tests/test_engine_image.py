"""透明图处理测试使用合成素材，AI 路径仅注入已得到的 RGBA 掩码。"""
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageCms, ImageStat, JpegImagePlugin

from core.processors.transparent_processor import TransparentImageProcessor
from engine.adapters.transparent import flatten_jpg, load_source, run_image
from engine.application.output_plan import OutputPolicy, OutputSource, plan_outputs
from engine.features.transparent import check_capabilities, jpg_background, normalize_options


class TestOptions(unittest.TestCase):
    def test_layout_and_legacy_migration(self):
        self.assertTrue(normalize_options({})["enable_layout"])
        self.assertEqual(normalize_options({})["jpg_background"], "")
        self.assertFalse(normalize_options({}, legacy=True)["enable_layout"])
        self.assertFalse(normalize_options({"enable_layout": False})["enable_layout"])
        old = normalize_options({
            "enable_canvas": True, "canvas_w": 200, "canvas_h": 100,
            "enable_resize": True, "resize_w": 80, "resize_h": 60,
            "canvas_color": "#00FFFFFF", "keep_matting": True,
        }, legacy=True)
        self.assertTrue(old["enable_layout"])
        self.assertEqual(old["subject_percent"], 40)
        self.assertFalse(old["keep_matting"])
        self.assertEqual(old["canvas_color"], "#FFFFFF00")
        self.assertEqual(normalize_options(old), old)
        current = normalize_options({"canvas_color": "#00FFFFFF", "jpg_background": "#0088FFFF"})
        self.assertEqual(current["canvas_color"], "#00FFFF")
        self.assertEqual(normalize_options(current), current)
        self.assertEqual(jpg_background(current), "#00FFFF")
        with self.assertRaisesRegex(ValueError, "JPG"):
            normalize_options(dict(normalize_options({}), enable_layout=False, output_format="jpg"))
        with self.assertRaisesRegex(ValueError, "JPG"):
            jpg_background({"enable_layout": True, "canvas_color": "#00FFFFFF"})

    def test_invalid_options(self):
        for options in (
            {"enable_matting": "false"}, {"output_format": "bmp"}, {"enable_layout": 1},
            {"canvas_w": 0}, {"subject_percent": 103}, {"canvas_color": "invalid"},
            {"alpha_threshold": True}, {"overwrite": True},
            {"reserve_left_percent": 40, "reserve_right_percent": 60},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                normalize_options(options)
        for color in ("#ffffff00", "#FFFFFF80"):
            with self.assertRaisesRegex(ValueError, "JPG"):
                normalize_options({"output_format": "jpg", "canvas_color": color})
        with self.assertRaisesRegex(ValueError, "JPG"):
            normalize_options({"output_format": "jpeg"}, legacy=True)
        with self.assertRaisesRegex(ValueError, "不透明"):
            normalize_options({"output_format": "jpg", "jpg_background": "#00001188"})

    def test_model_and_canvas_capability_checks(self):
        other = normalize_options({"enable_matting": True, "matting_model": "rmbg2", "matting_refine": True})
        self.assertFalse(other["matting_refine"])
        draft = normalize_options({"enable_matting": True, "matting_model": "ben2", "matting_refine": True})
        self.assertTrue(draft["matting_refine"])
        with self.assertRaisesRegex(ValueError, "AI 抠图"):
            check_capabilities(draft)
        huge = normalize_options({"canvas_w": 99999, "canvas_h": 99999})
        with self.assertRaisesRegex(ValueError, "像素"):
            check_capabilities(huge)
        check_capabilities(dict(huge, enable_layout=False))


class Prematted:
    """替代模型进程。保留真实裁边、画布与透明副本路径。"""
    def process(self, img, options):
        return TransparentImageProcessor()._post_matting(img, options, {})


class TestRunImage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "素材.png"
        self.subject = Image.new("RGBA", (32, 24), (11, 13, 99, 0))
        self.subject.paste((207, 50, 18, 128), (5, 4, 25, 20))
        self.subject.save(self.source)

    def plan(self, options, policy=None):
        return plan_outputs(
            [OutputSource("id1", str(self.source))],
            policy or OutputPolicy("custom", str(self.root / "成片"), auto_subfolder=False),
            normalize_options(options),
        )[0]

    def test_premultiplied_layout_and_trim(self):
        options = dict(canvas_w=80, canvas_h=64, canvas_color="#FFFFFF00",
                       subject_percent=50, subject_position="bottom_right")
        result = run_image(self.plan(options), options)
        json.dumps(result, ensure_ascii=False)
        self.assertEqual(result["details"]["trim_bbox"], (5, 4, 25, 20))
        self.assertEqual(result["details"]["paste_pos"], (40, 32))
        with Image.open(result["path"]) as out:
            self.assertEqual(out.size, (80, 64))
            self.assertEqual(out.getpixel((0, 0))[3], 0)
            self.assertEqual(out.getpixel((79, 63))[3], 128)
            self.assertIn("icc_profile", out.info)

    def test_exif_and_icc_alpha_round_trip(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        exif = Image.Exif()
        exif[274] = 6
        self.subject.save(self.source, icc_profile=profile, exif=exif)
        options = {"enable_layout": False, "enable_trim": False}
        result = run_image(self.plan(options), options)
        self.assertEqual(result["details"]["color_conversion"], "ICC → sRGB")
        with Image.open(result["path"]) as out:
            self.assertEqual(out.size, (24, 32))
            self.assertEqual(out.getexif().get(274, 1), 1)
            self.assertEqual(out.tobytes(), self.subject.transpose(Image.Transpose.ROTATE_270).tobytes())
            self.assertIn("sRGB", ImageCms.getProfileName(BytesIO(out.info["icc_profile"])))

    def test_invalid_profile_never_retagged_as_srgb(self):
        self.subject.save(self.source, icc_profile=b"invalid profile")
        item = self.plan({})
        with self.assertRaisesRegex(ValueError, "ICC"):
            run_image(item, {})
        self.assertFalse(Path(item.path).exists())

    def test_lab_tiff_is_converted_before_composition(self):
        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB"))
        color = (33, 72, 166)
        source = ImageCms.profileToProfile(Image.new("RGB", (5, 7), color), srgb, lab, outputMode="LAB")
        self.source = self.source.with_suffix(".tif")
        source.save(self.source, icc_profile=lab.tobytes())
        options = {"enable_layout": False, "enable_trim": False}
        result = run_image(self.plan(options), options)
        with Image.open(result["path"]) as decoded:
            self.assertEqual(decoded.mode, "RGBA")
            actual = decoded.getpixel((2, 3))
            self.assertEqual(actual[3], 255)
            self.assertLessEqual(max(abs(a - b) for a, b in zip(actual, color)), 3)

    def test_webp_alpha_round_trip(self):
        options = dict(enable_layout=False, enable_trim=False, output_format="webp")
        result = run_image(self.plan(options), options)
        with Image.open(result["path"]) as out:
            self.assertEqual(out.format, "WEBP")
            self.assertEqual(out.size, self.subject.size)
            self.assertIn("icc_profile", out.info)
        with load_source(result["path"]) as decoded:
            self.assertEqual(decoded.getchannel("A").tobytes(), self.subject.getchannel("A").tobytes())

    def test_jpg_hidden_rgb_and_translucent_edges(self):
        rgba = Image.new("RGBA", (192, 64), (200, 40, 20, 0))
        rgba.paste((200, 40, 20, 128), (64, 0, 128, 64))
        rgba.paste((200, 40, 20, 255), (128, 0, 192, 64))
        rgba.save(self.source)
        hidden = rgba.copy()
        hidden.paste((13, 90, 233, 0), (0, 0, 64, 64))
        for bg in ("#FFFFFF", "#102030"):
            reference = Image.alpha_composite(Image.new("RGBA", rgba.size, bg), rgba).convert("RGB")
            self.assertEqual(flatten_jpg(rgba, bg).tobytes(), reference.tobytes())
            self.assertEqual(flatten_jpg(hidden, bg).tobytes(), reference.tobytes())
            for canvas in (None, "#FFFFFF00", "#FFFFFF80", "#332211"):
                with self.subTest(bg=bg, canvas=canvas):
                    options = dict(enable_layout=bool(canvas), canvas_w=192, canvas_h=64,
                                   enable_trim=False, canvas_color=canvas or "#FFFFFF",
                                   subject_percent=100, jpg_background=bg)
                    png = run_image(self.plan(options), options)
                    jpg_options = dict(options, output_format="jpg")
                    jpg = run_image(self.plan(jpg_options), jpg_options)
                    self.assertEqual(jpg["details"]["jpg_background"],
                                     "#332211" if canvas == "#332211" else bg)
                    with Image.open(png["path"]) as final, Image.open(jpg["path"]) as decoded:
                        expected = Image.alpha_composite(
                            Image.new("RGBA", final.size, bg), final
                        ).convert("RGB")
                        self.assertEqual(decoded.size, expected.size)
                        self.assertEqual(JpegImagePlugin.get_sampling(decoded), 0)
                        self.assertIn("icc_profile", decoded.info)
                        error = ImageChops.difference(decoded, expected)
                        self.assertLessEqual(max(ImageStat.Stat(error).mean), 2)

    def test_sidecar_before_layout_even_when_source_replaced(self):
        options = dict(enable_matting=True, keep_matting=True, canvas_w=64, canvas_h=64)
        item = self.plan(options, OutputPolicy("overwrite"))
        with self.assertRaisesRegex(ValueError, "AI 抠图"):
            run_image(item, options, confirm_overwrite=True)
        result = run_image(item, options, processor=Prematted(), confirm_overwrite=True)
        json.dumps(result, ensure_ascii=False)
        self.assertEqual(result["path"], str(self.source))
        self.assertEqual(result["matting_path"], item.extra)
        with Image.open(result["path"]) as main, Image.open(item.extra) as side:
            self.assertEqual(main.size, (64, 64))
            self.assertEqual(main.getchannel("A").getextrema(), (255, 255))
            self.assertEqual(side.size, (20, 16))
            self.assertEqual(side.getchannel("A").getextrema(), (128, 128))

    def test_sidecar_failure_keeps_successful_jpg(self):
        options = dict(enable_matting=True, keep_matting=True, canvas_w=64, canvas_h=64,
                       output_format="jpg")
        item = self.plan(options)
        extra = Path(item.extra)
        extra.parent.mkdir(parents=True)
        extra.write_bytes(b"reserved")
        result = run_image(item, options, processor=Prematted())
        self.assertIsNone(result["matting_path"])
        self.assertIn("透明副本未写出", result["warnings"][-1])
        self.assertEqual(extra.read_bytes(), b"reserved")
        with Image.open(result["path"]) as main:
            self.assertEqual(main.format, "JPEG")
