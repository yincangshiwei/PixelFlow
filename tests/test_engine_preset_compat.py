"""通过 Qt 1.1.7 导出的固定样本验证旧预设、默认值、图层定位和像素。"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from PIL import Image, ImageFont

from engine.adapters.layers import overlay
from engine.features.registry import Features

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = json.loads((ROOT / "tests/fixtures/qt_1_1_7_features.json").read_text(encoding="utf-8"))


class PresetCompatibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.features = Features()

    def test_descriptors_defaults_and_migrated_presets(self):
        current = self.features.describe()
        self.assertEqual(len(current), 6)
        for baseline, actual in zip(REFERENCE["catalog"], current, strict=True):
            feature = baseline["feature_id"]
            with self.subTest(feature=feature):
                self.assertTrue(actual["available"])
                self.assertEqual({key: actual[key] for key in baseline if key != "defaults"},
                                 {key: val for key, val in baseline.items() if key != "defaults"})
                expected = deepcopy(baseline["defaults"])
                # 仅列出正式版明确引入的字段变换。迁移旧画布时不套用新建草稿的开关。
                if feature == "transparent_image":
                    expected["jpg_background"] = ""
                    expected.update(matting_protect_interior=False, ben3_hypothesis="auto", matting_smart=False)
                if feature in ("image_overlay", "img2doc"):
                    self.assertEqual(expected.pop("custom_fonts"), {})
                if feature == "basic_process":
                    expected.update(sizes=[], precision=dict(min_quality=10, allow_shrink=False,
                        min_width=1, min_height=1, keep_smaller=False), geometry=dict(
                        enable_rotate=False, rotate=0, flip_h=False, flip_v=False,
                        enable_crop=False, crop_mode="ratio", crop_w=1, crop_h=1, crop_anchor="center",
                        adapt_orientation=False, crop_x=0, crop_y=0, edge_color="auto", edge_tolerance=12,
                        enable_resize=False, resize_mode="long", resize_w=1200, resize_h=1200, no_upscale=True))
                if feature == "upscale":
                    expected["engines"]["imagesr"] = {"factor":"2","creativity":2}
                    dlss = expected["engines"]["dlss5"]
                    dlss["protect_alpha"] = dlss.pop("protect_transparent")
                migrated = self.features.normalize(feature, baseline["defaults"], legacy=True)
                self.assertEqual(migrated, expected)
                self.assertEqual(self.features.normalize(feature, migrated), migrated)
                if feature == "transparent_image":
                    self.assertFalse(migrated["enable_layout"])
                    self.assertEqual((migrated["canvas_w"], migrated["canvas_h"]), (1500, 1500))
                    expected.update(canvas_w=3000, canvas_h=3000)
                    expected["enable_layout"] = True
                    expected["matting_model"] = "ben3"
                    expected["matting_smart"] = True
                self.assertEqual(actual["defaults"], expected)

    @unittest.skipUnless(shutil.which("node"), "桌面参数核对需要 Node.js")
    def test_desktop_new_drafts(self):
        js = """import {defaults,catalog} from './desktop/renderer/domain/catalog.ts'
console.log(JSON.stringify([defaults(),catalog]))"""
        defaults, catalog = json.loads(subprocess.check_output(
            ["node", "--experimental-strip-types", "--input-type=module", "-e", js],
            cwd=ROOT, timeout=20))
        self.assertEqual(list(catalog), [d["feature_id"] for d in REFERENCE["catalog"]])
        for actual in self.features.describe():
            feature = actual["feature_id"]
            with self.subTest(feature=feature):
                self.assertEqual(catalog[feature]["resume"], actual["supports_resume"])
                options = actual["defaults"]
                if feature == "transparent_image":
                    self.assertFalse(options.pop("keep_matting"))  # 由输出策略控制。
                self.assertEqual(defaults[feature], options)

    def test_overlay_pixels_and_coordinates(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            logo = home / "标志.png"
            Image.new("RGBA", (20, 80), "#ff3021").save(logo)
            image = dict(type="image", image_path=str(logo), x=206, y=98,
                         width=76, height=32, keep_aspect=True, shrink_to_fit=True, keep_inside=True)
            text = dict(type="text", source="fixed", content="Pixel Flow", font_size=24, x=19, y=9,
                        font_family="Test", match_column=0, data_column=0,
                        box_width=28, box_height=33, auto_wrap=True, auto_shrink=True)
            cases = [
                dict(image, layout_mode="free"),
                dict(image, layout_mode="anchor", anchor="center_right", margin=2, offset_y=1),
                dict(text, layout_mode="free"),
                dict(text, layout_mode="anchor", anchor="center_left", margin=4, offset_x=3, v_align="bottom"),
            ]
            # 固定使用 Pillow 内置字体，避免因系统字体或用户选项影响字形和换行。
            font = home / "sample.ttf"
            font.write_bytes(ImageFont.load_default(size=24).font_bytes)
            presets = [dict(output_format="JPEG", elements=[layer], custom_fonts={"Test": str(font)})
                       for layer in cases]
            for index, (raw, old) in enumerate(zip(presets, REFERENCE["layers"], strict=True)):
                with self.subTest(layer=index):
                    options = self.features.normalize("image_overlay", raw, legacy=True)
                    self.assertEqual(options["output_format"], "jpg")
                    self.assertEqual(self.features.normalize("image_overlay", options), options)
                    result, info = overlay(Image.new("RGBA", (241, 127), "#142134"), options, "素材.png")
                    layer = info["overlays"][0]
                    self.assertEqual(layer["type"], old["type"])
                    self.assertEqual(list(layer["position"]), old["position"])
                    if old["type"] == "image":
                        self.assertEqual(list(layer["box_size"]), old["size"])
                    else:
                        self.assertEqual(layer["overflow"], old["overflow"])
                        self.assertEqual(int(layer["font_size"]), old["font_size"])
                    self.assertEqual(sha256(result.tobytes()).hexdigest(), old["sha256"])


class MigratedLayerOptions(unittest.TestCase):
    def test_page_placement_and_image_dimensions(self):
        options = Features().normalize("img2doc", {"overlay_layers": [
            {"type": "text", "text": "说明"},
            {"type": "image", "path": "图标.png", "w_cm": 3, "h_cm": 2},
        ]}, legacy=True)
        text, picture = options["overlay_layers"]
        self.assertEqual((text["x"], text["y"], text["size"], text["color"]), (1, 17, 12, "#000000"))
        self.assertTrue(text["naturalText"])
        self.assertFalse(picture["keepRatio"])
        self.assertEqual((picture["width"], picture["height"]), (3, 2))
        self.assertEqual((picture["x"], picture["y"]), (26, .5))
