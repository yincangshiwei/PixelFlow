"""A02 以文件、画面、近似三层证据分别核对，不允许建议改动任何源文件。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from engine.adapters.state import current_version
from engine.domain.output import OutputSource
from engine.features import dedupe


def sample():
    canvas = Image.new("RGB", (640, 400), "#eeeeee")
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((140, 30, 470, 370), fill="#008080")
    draw.rectangle((105, 100, 260, 290), fill="#ae3430")
    draw.text((117, 110), "A02", font_size=55, fill="white")
    return canvas


def source(path):
    return OutputSource(str(path), str(path), source_version=current_version(path))


def ignore(*args):
    pass


class DedupeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()

    def add(self, name, image, **options):
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        if isinstance(image, bytes):
            path.write_bytes(image)
        else:
            image.save(path, **options)
        return path

    def scan(self, paths, **options):
        return dedupe.analyze("dedupe", [source(path) for path in paths], options, ignore)

    def test_mixed_batch_file_pixel_and_near_matches_keep_different_details(self):
        canvas = sample()
        base = self.add("A/item.png", canvas)
        detail = canvas.copy()
        detail.paste((40, 40, 40), (275, 215, 294, 241))
        paths = [
            base, self.add("B/copy.png", base.read_bytes()), self.add("B/item.bmp", canvas),
            self.add("B/small.png", canvas.resize((128, 80))),
            self.add("A/export.jpg", canvas, quality=65), self.add("A/detail.png", detail),
            self.add("B/item.png", Image.new("RGB", canvas.size, "blue")),
            self.add("A/bad.jpg", b"not a photo")
        ]
        before = [p.read_bytes() for p in paths]
        self.assertEqual(len(set(before)), 7)
        exact = self.scan(paths, similar=False)
        self.assertEqual([r["match"] for r in exact],
                         ["best", "file", "pixels", "unique", "unique", "unique", "unique", "error"])
        self.assertEqual(exact[0]["reason"], "order")
        matches = self.scan(paths)
        self.assertEqual([r["group"] for r in matches], [1] * 6 + [0, 0])
        self.assertCountEqual([r["match"] for r in matches],
                              ["best", "file", "pixels", "similar", "similar", "similar", "unique", "error"])
        self.assertEqual([r["keep"] for r in matches], [True, False, False] + [True] * 5)
        self.assertEqual([r["peer"] for r in matches[1:3]], [str(base), str(base)])
        self.assertTrue(matches[-1]["error"])
        self.assertEqual(before, [p.read_bytes() for p in paths])
        self.assertEqual(len(list(self.folder.glob("*/*"))), len(paths))

    def test_qualities_prefer_sharp_original_over_scaled_and_blurred(self):
        base = sample()
        paths = [
            self.add("small.png", base.resize((128, 80))),
            self.add("blur.png", base.filter(ImageFilter.GaussianBlur(6))),
            self.add("best.png", base)
        ]
        self.assertEqual(self.scan(paths)[1]["match"], "unique")
        rows = self.scan(paths, threshold=97)
        self.assertEqual([row["match"] for row in rows], ["similar", "similar", "best"])
        self.assertGreater(rows[2]["clarity"], rows[1]["clarity"])
        self.assertEqual(rows[2]["reason"], "quality")
        self.assertTrue(all(r["keep"] for r in rows))
        self.assertEqual([row["peer"] for row in rows[:2]], [str(paths[2])] * 2)

    def test_transparent_pixels_and_exif_compare_the_displayed_image(self):
        canvas = sample().convert("RGBA")
        canvas.putpixel((0, 0), (56, 34, 129, 0))
        a = self.add("transparent.png", canvas)
        canvas.putpixel((0, 0), (212, 255, 145, 0))
        b = self.add("other.png", canvas)
        exif = Image.Exif()
        exif[274] = 6
        c = self.add("portrait.png", canvas.transpose(Image.Transpose.ROTATE_90), exif=exif)
        canvas.putpixel((0, 0), (212, 255, 145, 1))
        d = self.add("slightly-visible.png", canvas)
        rows = self.scan([a, b, c, d], similar=False)
        self.assertEqual([r["match"] for r in rows], ["best", "pixels", "pixels", "unique"])
        self.assertEqual((rows[2]["width"], rows[2]["height"]), (640, 400))

    def test_exact_alias_inside_visual_group_is_compared_to_its_own_file(self):
        original = sample()
        first = self.add("base.png", original)
        second = self.add("reencoded.bmp", original)
        copy = self.add("copy.bmp", second.read_bytes())
        with patch.object(dedupe, "load_source", wraps=dedupe.load_source) as load:
            rows = self.scan([first, second, copy])
            self.assertEqual(load.call_count, 2)
        self.assertEqual([r["match"] for r in rows], ["best", "pixels", "file"])
        self.assertEqual(rows[-1]["peer"], str(second))
        self.assertTrue(self.scan([copy])[0]["keep"])

    def test_identical_first_frames_and_high_depth_do_not_drop_different_files(self):
        base = Image.new("RGB", (25, 25), "white")
        a, b = [self.add(f"{color}.gif", base, save_all=True,
                         append_images=[Image.new("RGB", base.size, color)]) for color in ("green", "red")]
        c = self.add("copy.gif", a.read_bytes())
        deep = [self.add(f"{level}.png", Image.new("I;16", base.size, level)) for level in (1000, 1001)]
        rows = self.scan([a, b, c, *deep])
        self.assertTrue(all(row["bytes_only"] for row in rows))
        self.assertEqual([r["match"] for r in rows], ["best", "unique", "file", "unique", "unique"])

    def test_uniform_colors_and_aspect_ratio_preserved(self):
        rows = self.scan([self.add(f"{i}.png", Image.new("RGB", size, (level, 60, 90)))
                          for i, (size, level) in enumerate([
                              ((20, 20), 10), ((20, 20), 11), ((40, 40), 10), ((20, 40), 10)
                          ])])
        self.assertEqual([r["match"] for r in rows], ["similar", "unique", "best", "unique"])
        self.assertTrue(all(r["keep"] for r in rows))

    def test_independent_textures_with_same_average_color_do_not_match(self):
        rng = np.random.default_rng(10)
        images = [Image.fromarray(rng.integers(0, 256, (960, 1280, 3), dtype=np.uint8))
                  for _ in range(2)]
        rows = self.scan([self.add(f"texture-{i}.bmp", image) for i, image in enumerate(images)])
        self.assertEqual([r["match"] for r in rows], ["unique", "unique"])

    def test_threshold_boundary_and_no_transitive_chaining(self):
        pictures = []
        for value in (100, 105, 110):
            thumb = np.full((32, 32, 4), value, dtype=np.uint8)
            thumb[:, :, 3] = 255
            pictures.append(dedupe._Picture(300, 200, 30, thumb))
        groups = list(dedupe._similar(pictures, 98, ignore))
        self.assertEqual(len(groups), 2)
        self.assertIs(groups[0][1][0][0], pictures[1])
        self.assertEqual(groups[0][1][0][1], 98.0)
        self.assertIs(groups[1][0], pictures[2])
        self.assertEqual(len(list(dedupe._similar(pictures, 99, ignore))), 3)
        self.assertEqual(len(list(dedupe._similar(pictures, 96, ignore))), 1)

    def test_invalid_options_rejected_before_reading(self):
        for raw in (None, [], {"extra": True}, {"threshold": False}, {"threshold": 97.0},
                    {"threshold": 84}, {"threshold": 100}, {"similar": 1}):
            with self.subTest(raw), self.assertRaises(ValueError):
                dedupe.analyze("dedupe", [], raw, ignore)
        with self.assertRaises(ValueError):
            dedupe.analyze("info", [], {}, ignore)

    def test_moved_and_stale_are_local_errors_and_never_dropped(self):
        paths = [self.add(f"{i}.png", sample()) for i in range(4)]
        sources = [source(p) for p in paths]
        paths[1].rename(self.folder / "moved.png")
        paths[2].write_bytes(b"changed")
        rows = dedupe.analyze("dedupe", sources, {}, ignore)
        self.assertEqual([r["match"] for r in rows], ["best", "error", "error", "file"])
        self.assertEqual([r["keep"] for r in rows], [True, True, True, False])

    def test_changed_during_decode_never_enters_group(self):
        paths = [self.add(f"{i}.png", sample()) for i in range(2)]
        load = dedupe.load_source

        def modified(path):
            image = load(path)
            if path == paths[0]:
                path.write_bytes(b"changed")
            return image

        with patch.object(dedupe, "load_source", modified):
            self.assertEqual([r["match"] for r in self.scan(paths)], ["error", "unique"])

    def test_progress_and_cancel_in_decoding_or_comparison(self):
        paths = [self.add("one.png", sample()), self.add("two.jpg", sample())]
        sources = [source(p) for p in paths]
        steps = []
        dedupe.analyze("dedupe", sources, {}, lambda i, n: steps.append((i, n)))
        self.assertEqual(steps, sorted(steps))
        self.assertEqual(steps[-1], (4, 4))
        for stop in (0, 2):
            def cancel(i, total):
                if i == stop:
                    raise InterruptedError

            with self.assertRaises(InterruptedError):
                dedupe.analyze("dedupe", sources, {}, cancel)
        with patch.object(dedupe, "_visible_digest", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.scan(paths)
