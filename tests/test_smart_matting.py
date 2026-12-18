"""智能抠图增强的逐图判断、坐标还原、证据冲突及批量隔离。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from core.matting.smart import prepare_smart
from core.processors import transparent_processor as processor
from engine.adapters.previews import Previews
from engine.features.transparent import normalize_options


def product(color="#505e74", box=(38, 62, 128, 178)):
    source = Image.new("RGBA", (320, 260), "white")
    source.paste(color, box)
    return source


def predict(image, **kwargs):
    # 模拟模型给出近似正确的商品外框，但误删了一块内芯。
    mask = image.convert("L").point(lambda value: 255 if value < 253 else 0)
    x, y, r, b = mask.getbbox()
    mask.paste(0, (x + 12, y + 12, r - 12, b - 12))
    result = image.convert("RGBA")
    result.putalpha(mask)
    if guide := kwargs.get("guide"):
        guide.native, guide.chosen = 0, 1
    return result


class SmartMatting(unittest.TestCase):
    def setUp(self):
        self.processor = processor.TransparentImageProcessor()
        self.options = normalize_options(dict(enable_matting=True, matting_model="ben3",
                                              enable_trim=False, enable_layout=False, matting_smart=True))
        self.enterContext(patch.object(processor, "ensure_matting_session_ready", return_value={}))
        self.model = self.enterContext(patch.object(processor, "remove_background", side_effect=predict))

    def test_focus_and_low_contrast_restore_full_source_without_retinting(self):
        source = product("#f0f1f2")
        original = source.tobytes()
        result, info = self.processor.process(source, self.options)
        smart = info["matting_smart"]
        self.assertTrue(smart["contrast"])
        self.assertEqual((smart["native"], smart["chosen"]), (0, 1))
        work = self.model.call_args.args[0]
        self.assertLess(work.width, source.width)
        self.assertLess(work.getpixel((work.width//2, work.height//2))[0], 240)
        self.assertEqual(result.size, source.size)
        self.assertEqual(result.getbbox(), (38, 62, 128, 178))
        self.assertEqual(source.tobytes(), original)
        self.assertEqual(result.convert("RGB").tobytes(), source.convert("RGB").tobytes())
        self.assertEqual(result.getpixel((72, 100)), source.getpixel((72, 100)))
        self.model.assert_called_once()

    def test_internal_white_label_and_hole_follow_model_and_protection_is_separate(self):
        source = product()
        source.paste("white", (55, 80, 110, 145))
        for opacity in (0, 255):
            def model(image, **kwargs):
                result = predict(image, **kwargs)
                result.paste((255, 255, 255, opacity), (50, 50, 80, 80))
                return result

            self.model.side_effect = model
            plan = prepare_smart(source)
            point = (plan.box[0] + 60, plan.box[1] + 60)
            self.assertEqual(plan.guide.mask.getpixel((60, 60)), 128)
            result, _ = self.processor.process(source, self.options)
            self.assertEqual(result.getpixel(point)[3], opacity)
            filled, _ = self.processor.process(source, dict(self.options, matting_protect_interior=True))
            self.assertEqual(filled.getpixel(point)[3], 255)

    def test_footer_recognition_rejects_solid_bar_and_keeps_other_product(self):
        source = product()
        source.paste("navy", (212, 88, 295, 180))
        draw = ImageDraw.Draw(source)
        draw.text((160, 240), "EG01-3814-GM03-DB003", fill="black", font_size=13, anchor="mm")
        plan = prepare_smart(source)
        self.assertTrue(plan.footer)
        self.assertLess(plan.box[3], 234)
        self.assertEqual(plan.subjects, 2)
        result, info = self.processor.process(source, self.options)
        self.assertIn("已排除底部独立区域", info["matting_smart_note"])
        for x, expected in [(90, 255), (160, 0), (260, 255)]:
            self.assertEqual(result.getpixel((x, 120))[3], expected)
        self.assertIsNone(result.crop((0, 230, 320, 260)).getbbox())
        source.paste("black", (35, 234, 290, 250))
        self.assertFalse(prepare_smart(source).footer)

    def test_unreliable_background_skips_focus_and_existing_alpha_remains_a_ceiling(self):
        edge = product(box=(0, 40, 140, 210))
        transparent = product()
        transparent.putpixel((45, 63), (80, 94, 116, 0))
        for source in (edge, transparent):
            result, info = self.processor.process(source, self.options)
            self.assertIs(self.model.call_args.args[0], source)
            self.assertNotIn("guide", self.model.call_args.kwargs)
            self.assertTrue(info["matting_smart"]["review"])
            self.assertIn("复核", info["matting_smart_note"])
        self.assertEqual(result.getpixel((45, 63))[3], 0)
        self.assertTrue(prepare_smart(Image.new("RGB", (1, 1))).review)

    def test_preview_caches_enhancement_separately_and_reuses_it_for_protection(self):
        source = product()
        directory = self.enterContext(tempfile.TemporaryDirectory())
        previews = Previews(Path(directory), None, None, None)
        self.addCleanup(previews.close)
        ordinary, info = previews.transparent(source, dict(self.options, matting_smart=False), "product")
        self.assertNotIn("matting_smart_note", info)
        self.assertEqual(ordinary.getpixel((72, 100))[3], 0)
        smart, info = previews.transparent(source, self.options, "product")
        self.assertEqual(smart.getpixel((72, 100))[3], 255)
        self.assertIn("已补回主体色块", info["matting_smart_note"])
        protected = dict(self.options, matting_protect_interior=True)
        combined, meta = previews.transparent(source, protected, "product")
        self.assertTrue(meta["matting_protect_interior"])
        self.assertEqual(meta["matting_smart"], info["matting_smart"])
        self.assertEqual(previews.transparent(source, self.options, "product")[1], info)
        self.assertEqual(self.model.call_count, 2)
        actual, details = self.processor.process(source, protected)
        self.assertEqual(combined.tobytes(), actual.tobytes())
        self.assertEqual(details["matting_smart_note"], meta["matting_smart_note"])

    def test_conflict_retries_full_image_once_with_manual_hypothesis(self):
        source = product()
        self.model.side_effect = lambda image, **k: Image.new("RGBA", image.size, (1, 2, 3, 0))
        result, info = self.processor.process(source, dict(self.options, ben3_hypothesis="0"))
        self.assertEqual([c.kwargs["hypothesis"] for c in self.model.call_args_list], [0, 0])
        self.assertIs(self.model.call_args.args[0], source)
        self.assertIsNone(result.getbbox())
        self.assertIn("冲突", info["matting_smart_note"])

    def test_batch_only_guides_eligible_items(self):
        source = product()
        def batch(images, *, guides, **kwargs):
            self.assertIsNotNone(guides[0])
            self.assertEqual(guides[1:], [None, None])
            return [predict(im, guide=g) for im, g in zip(images, guides)]

        with patch.object(processor, "remove_background_batch", side_effect=batch) as call:
            rows = self.processor.process_many(
                [source, source, product(box=(0, 62, 128, 178))],
                [self.options, dict(self.options, matting_smart=False), self.options])
            call.assert_called_once()
        self.assertEqual([im.getpixel((80, 100))[3] for im, _ in rows], [255, 0, 0])
        self.assertNotIn("matting_smart_note", rows[1][1])
        self.assertTrue(rows[2][1]["matting_smart"]["review"])

    def test_manual_and_other_models_bypass_candidate_scoring(self):
        for mid in ("ben3", "ben2", "rmbg2"):
            opts = normalize_options(dict(self.options, matting_model=mid, ben3_hypothesis="2"))
            result, info = self.processor.process(product(), opts)
            self.assertNotIn("guide", self.model.call_args.kwargs)
            self.assertEqual(result.getpixel((80, 100))[3], 255)
            self.assertEqual(info["matting_smart"]["chosen"], 2 if mid == "ben3" else None)
        source = product()
        result, info = self.processor.process(source, dict(self.options, enable_matting=False))
        self.assertNotIn("matting_smart", info)
        self.assertEqual(result.tobytes(), source.tobytes())
