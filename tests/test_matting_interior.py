"""保护主体内部时核对软边、开口、原图透明度及不同批处理参数。"""
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from core.matting.interior import protect_interior
from core.processors import transparent_processor as processor
from engine.features.transparent import normalize_options


def frame():
    image = Image.new("RGBA", (50, 36), (30, 20, 10, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 3, 45, 32), fill=(30, 20, 10, 77))
    draw.rectangle((5, 4, 44, 31), fill=(30, 20, 10, 190))
    draw.rectangle((6, 5, 43, 30), fill=(30, 20, 10, 255))
    draw.rectangle((12, 10, 37, 25), fill=(30, 20, 10, 0))
    draw.rectangle((17, 12, 30, 16), fill=(30, 20, 10, 203))
    return image


class Interior(unittest.TestCase):
    def setUp(self):
        self.original = Image.new("RGBA", (50, 36), (201, 211, 221, 255))

    def test_restore_soft_and_missing_interior_without_touching_outer_edge_or_inputs(self):
        image = frame()
        self.original.putpixel((26, 19), (255, 100, 90, 0))
        self.original.putpixel((26, 20), (255, 100, 90, 96))
        self.original.putpixel((4, 13), (1, 2, 3, 0))
        before = self.original.tobytes()
        result = protect_interior(self.original, image)
        self.assertEqual(result.crop((6, 5, 44, 31)).tobytes(),
                         self.original.crop((6, 5, 44, 31)).tobytes())
        self.assertEqual(result.getpixel((4, 13))[3], 0)
        for x in (0, 4, 5, 44, 45, 49):
            self.assertEqual(result.getpixel((x, 18)), image.getpixel((x, 18)))
        self.assertEqual(before, self.original.tobytes())
        self.assertEqual(image.tobytes(), frame().tobytes())

    def test_side_and_diagonal_openings_stay_transparent(self):
        for diagonal in (True, False):
            image = frame()
            for x in range(13):
                image.putpixel((x, x if diagonal else 20), (30, 20, 10, 0))
            fixed = protect_interior(self.original, image)
            self.assertEqual(fixed.getpixel((25, 20))[3], 0)

    def test_disjoint_frames_and_border_contact(self):
        mask = Image.new("RGBA", self.original.size)
        draw = ImageDraw.Draw(mask)
        for x in (0, 30):
            draw.rectangle((x, 0, x+19, 35), outline="white", width=2)
        result = protect_interior(self.original, mask)
        self.assertEqual([result.getpixel((x, 18))[3] for x in (8, 25, 40)], [255, 0, 255])

    def test_no_outline_does_not_invent_a_subject(self):
        for size in [(1, 1), (64, 1), (50, 36), (900, 600)]:
            mask = Image.new("RGBA", size, (22, 33, 44, 16))
            self.assertEqual(protect_interior(Image.new("RGB", size), mask).tobytes(), mask.tobytes())

    def test_model_scope_mixed_settings_and_disabled_matting(self):
        run = processor.TransparentImageProcessor()
        opts = normalize_options(dict(enable_matting=True, enable_layout=False, enable_trim=False,
                                      matting_protect_interior=True, ben3_hypothesis="1"))
        with patch.object(processor, "ensure_matting_session_ready", return_value={}), \
             patch.object(processor, "remove_background_batch", return_value=[frame(), frame()]) as batch, \
             patch.object(processor, "remove_background", side_effect=lambda *a, **k: frame()) as single:
            source = self.original
            plain = dict(opts, matting_protect_interior=False)
            pair = run.process_many([source, source], [opts, plain])
            self.assertEqual(batch.call_args.kwargs["hypothesis"], 1)
            self.assertEqual([im.getpixel((25, 20))[3] for im, _ in pair], [255, 0])
            run.process_many([source, source], [opts, dict(opts, ben3_hypothesis="0")])
            self.assertEqual([c.kwargs["hypothesis"] for c in single.call_args_list], [1, 0])
            for mid in ("ben2", "rmbg2"):
                other = normalize_options(dict(opts, matting_model=mid, matting_refine=True))
                self.assertEqual(other["ben3_hypothesis"], "auto")
                fixed, _ = run.process(source, other)
                self.assertEqual(fixed.getpixel((25, 20)), source.getpixel((25, 20)))
                self.assertIsNone(single.call_args.kwargs["hypothesis"])
            unchanged, _ = run.process(frame(), dict(opts, enable_matting=False))
            self.assertEqual(unchanged.tobytes(), frame().tobytes())
            self.assertEqual(single.call_count, 4)
            batch.assert_called_once()
