"""按真实编码字节比较基础处理的试压图、单图、批量和工作流输出。"""
import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from random import Random
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from core.precision import default_precision, normalize_precision
from engine.adapters.image_outputs import encode_image
from engine.adapters.transparent import load_source
from test_engine_features import LocalCase


def options(target=10, fmt="jpg", **precision):
    return dict(enable_compress=True, compress_mode="size", target_size_kb=target,
                output_format=fmt, precision=precision)


def noise():
    return Image.frombytes("RGB", (450, 300), Random(320).randbytes(450 * 300 * 3))


class PrecisionTests(LocalCase):
    def add(self, name, image, **kwargs):
        path = self.src / name
        image.save(path, **kwargs)
        entry, = self.call("import.add", paths=[str(path)])["entries"]
        return {key: entry[key] for key in ("entry_id", "source_version")}

    def preview(self, source, params):
        return self.call("preview.request", **source, feature_id="basic_process", schema_version=1,
                         purpose="draft", revision=1, options=params, viewport={"max_size": 1024})

    def compare(self, source, params, folder):
        view = self.preview(source, params)
        row, = self.success("basic_process", params, ids=[source["entry_id"]],
                            policy={"mode": "custom", "root_dir": str(self.out / folder)})
        actual = Path(row["path"])
        details = view["details"]
        for key in ("bytes", "quality", "target_bytes", "original_encoding", "shrunk", "shrink_attempted"):
            self.assertEqual(details.get(key), row["details"].get(key))
        self.assertEqual(details["warnings"], row["warnings"])
        self.assertEqual(details["bytes"], actual.stat().st_size)
        self.assertEqual(details["target_bytes"], params["target_size_kb"] * 1024)
        with Image.open(self.data / "cache" / "previews" / (view["resource_id"] + ".png")) as draft, \
                load_source(actual) as image:
            self.assertEqual((view["width"], view["height"]), image.size)
            self.assertEqual((row["width"], row["height"]), image.size)
            self.assertEqual(tuple(details["compression_size"]), image.size)
            self.assertEqual(draft.convert("RGBA").tobytes(), image.tobytes())
        return row

    def test_validation_and_old_defaults(self):
        self.assertEqual(normalize_precision({}), default_precision())
        self.assertEqual(default_precision(), {"min_quality": 10, "min_width": 1, "min_height": 1,
                                               "allow_shrink": False, "keep_smaller": False})
        for raw in (None, [], {"min_quality": True}, {"max_quality": 80}, {"min_quality": 96},
                    {"min_width": 0}, {"min_height": 100000}, {"allow_shrink": 1}, {"keep_smaller": "true"}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                normalize_precision(raw)
        self.plan("basic_process", options(min_quality=4.5), error=True)

    def test_same_format_copy_preserves_exif_but_never_swallows_edits(self):
        exif = Image.Exif()
        exif[274], exif[315] = 6, "Photographer"
        source = self.add("相机.jpeg", Image.new("RGB", (340, 120), "green"), exif=exif)
        original = (self.src / "相机.jpeg").read_bytes()
        params = options(50, keep_smaller=True, allow_shrink=True)
        with patch("engine.adapters.image_outputs.compress_to_limit", side_effect=AssertionError):
            row = self.compare(source, params, "原样")
        self.assertEqual(Path(row["path"]).read_bytes(), original)
        self.assertTrue(row["details"]["original_encoding"])
        self.assertNotIn("quality", row["details"])
        self.assertEqual((row["width"], row["height"]), (120, 340))
        for name, change in (("DPI", {"enable_dpi": True, "dpi": 500}), ("格式", {"output_format": "webp"}),
                             ("转向", {"geometry": {"enable_rotate": True, "rotate": 90}}),
                             ("原配置", {"precision": {}})):
            row = self.compare(source, {**params, **change}, name)
            self.assertNotIn("original_encoding", row["details"])
            self.assertEqual(row["details"]["quality"], 95)
            with Image.open(row["path"]) as saved:
                self.assertEqual(saved.size, (340, 120) if name == "转向" else (120, 340))
                self.assertNotIn(274, saved.getexif())
                if name == "DPI":
                    self.assertEqual(saved.info["dpi"], (500, 500))
        self.assertEqual((self.src / "相机.jpeg").read_bytes(), original)

    def test_shrink_only_after_floor_overflows_and_keep_alpha(self):
        image = noise()
        image.putalpha(Image.linear_gradient("L").resize(image.size))
        source = self.add("渐变.png", image)
        for fmt in ("jpg", "webp"):
            params = options(fmt=fmt, min_quality=75, min_width=120, min_height=80, allow_shrink=True)
            with patch("core.rust_pixels.bundled_pixels", return_value=None):
                row = self.compare(source, params, fmt)
            self.assertTrue(row["details"]["shrunk"])
            self.assertGreaterEqual(row["details"]["quality"], 75)
            self.assertLessEqual(row["details"]["bytes"], 10240)
            self.assertTrue(120 <= row["width"] < image.width)
            self.assertTrue(80 <= row["height"] < image.height)
            self.assertAlmostEqual(row["width"] * 2 / 3, row["height"], delta=.5)
            if fmt == "webp":
                with Image.open(row["path"]) as saved:
                    alpha = saved.getchannel("A")
                    self.assertLess(alpha.getextrema()[0], 8)
                    self.assertGreater(alpha.getextrema()[1], 247)

    def test_webp_neighbour_quality_prevents_unnecessary_resize(self):
        # Pillow 12.2.0 加上项目的 sRGB 描述后，质量 12 为 1026 字节，13 恰为 1024。
        img = Image.new("RGB", (160, 120), "white")
        draw = ImageDraw.Draw(img)
        rng = Random(13)
        for _ in range(11):
            x, y = rng.randrange(160), rng.randrange(120)
            draw.rectangle((x, y, x + rng.randrange(30), y + rng.randrange(30)),
                           fill=tuple(rng.randrange(255) for _ in range(3)))
        source = self.add("非单调.png", img)
        for minimum in (10, 12):
            params = options(1, "webp", min_quality=minimum, allow_shrink=True)
            with patch("core.precision.resize_image", side_effect=AssertionError):
                row = self.compare(source, params, str(minimum))
            self.assertEqual(row["details"]["quality"], 13)
            self.assertEqual(row["details"]["bytes"], 1024)
            self.assertEqual((row["width"], row["height"]), img.size)
            self.assertFalse(row["warnings"])

    def test_codec_edge_limits_never_bypass_user_permission_or_size_floor(self):
        for fmt, size, expected, limit in (("webp", (18000, 180), (16383, 164), 16383),
                                           ("jpg", (1, 65501), (1, 65500), 65500)):
            img = Image.new("RGB", size, "green")
            source = self.add(fmt + ".png", img)
            for precision, reason in (({}, "允许缩小"), ({"allow_shrink": True, "min_height": expected[1]+1},
                                                        "尺寸下限")):
                params = options(500, fmt, **precision)
                with self.assertRaisesRegex(ValueError, f"{limit}.*{reason}"):
                    encode_image(img, BytesIO(), fmt, {**params, "quality": 85}, {}, [])
            params = options(500, fmt, allow_shrink=True, min_height=expected[1])
            view = self.preview(source, params)
            row, = self.success("basic_process", params, ids=[source["entry_id"]])
            self.assertEqual((view["width"], view["height"]), expected)
            self.assertTrue(view["details"]["shrunk"])
            self.assertEqual(view["details"]["bytes"], Path(row["path"]).stat().st_size)
            self.assertEqual(view["details"]["quality"], row["details"]["quality"])
            with Image.open(row["path"]) as saved:
                saved.load()
                self.assertEqual(saved.size, expected)

    def test_failed_limits_report_reason_and_do_not_degrade_dimensions(self):
        source = self.add("细节.png", noise())
        for width, allow, goal, reason in ((1, False, 10, "未允许缩小"), (451, True, 10, "已达尺寸下限"),
                                           (400, True, 10, "缩至尺寸下限"), (1, True, 1, "缩至尺寸下限")):
            row = self.compare(source, options(goal, min_width=width, min_quality=75, allow_shrink=allow),
                               f"{width}-{goal}")
            self.assertIn(reason, row["warnings"][0])
            self.assertEqual(row["details"]["quality"], 75)
            self.assertGreater(row["details"]["bytes"], goal * 1024)
            self.assertEqual((row["width"], row["height"]), (450, 300))

    def test_mixed_batch_decides_per_photo(self):
        # 与设计记录使用同一批样本。各组统一 100 KB，逐次增加选项，验证每一步的影响。
        rng = np.random.default_rng(42)
        def random_image(w, h):
            return Image.fromarray(rng.integers(0, 256, (h, w, 3), np.uint8))
        sources = [self.add("已达标.jpg", random_image(320, 240), quality=65),
                   self.add("易压缩.png", Image.new("RGB", (1600, 1200), (210, 210, 210))),
                   self.add("复杂.png", random_image(640, 480)), self.add("难压缩.png", random_image(1600, 1200))]

        def run(name, **settings):
            rows = self.success("basic_process", options(100, **settings),
                                ids=[source["entry_id"] for source in sources],
                                policy={"mode": "custom", "root_dir": str(self.out / name)})
            for row in rows:
                self.assertEqual(Path(row["path"]).stat().st_size, row["details"]["bytes"])
                with Image.open(row["path"]) as output:
                    self.assertEqual(output.size, (row["width"], row["height"]))
            return [row["details"] for row in rows]

        legacy = run("默认")
        kept = run("保留", keep_smaller=True)
        shrunk = run("允许缩小", keep_smaller=True, allow_shrink=True, min_quality=60, min_width=300, min_height=200)
        self.assertGreater(legacy[0]["bytes"], kept[0]["bytes"])
        self.assertTrue(kept[0]["original_encoding"])
        self.assertEqual(legacy[1:], kept[1:])
        self.assertLess(kept[2]["quality"], 60)
        self.assertGreater(kept[3]["bytes"], 102400)
        self.assertEqual(shrunk[:2], kept[:2])
        self.assertTrue(all(item["shrunk"] and item["quality"] >= 60 for item in shrunk[2:]))
        self.assertTrue(all(item["bytes"] <= 102400 for item in shrunk))

    def test_single_reuses_only_the_latest_edit(self):
        source = self.add("编辑.jpg", noise(), quality=94)
        step = self.call("single.apply", **source, feature_id="basic_process",
                         options=options(10, min_quality=70, allow_shrink=True))
        edit = {**source, "edit_id": step["edit_id"]}
        params = options(10, keep_smaller=True)
        view = self.preview(edit, params)
        self.assertTrue(view["details"]["original_encoding"])
        self.assertLess(view["width"], 450)
        applied = self.call("single.apply", **edit, feature_id="basic_process", options=params)
        for name, record in (("first.jpg", step), ("second.jpg", applied)):
            self.call("single.save", **source, edit_id=record["edit_id"], target=str(self.out / name))
        self.assertEqual((self.out / "first.jpg").read_bytes(), (self.out / "second.jpg").read_bytes())

    def test_workflow_result_passes_resized_pixels_to_next_node(self):
        folder = self.root / "工作流输入"
        folder.mkdir()
        noise().save(folder / "图.png")
        example = Path(__file__).resolve().parents[1] / "docs/examples/抠图留档与并行压缩.pixelflow.json"
        flow = json.loads(example.read_text(encoding="utf-8-sig"))
        source, first = flow["nodes"][0], flow["nodes"][-1]
        source["params"]["path"] = str(folder)
        second = deepcopy(first)
        first["params"].update(options(min_quality=75, allow_shrink=True))
        second["id"] = "next"
        second["params"].update(output_format="png", enable_compress=False)
        second["output"]["name"] = "后续"
        flow["nodes"] = [source, first, second]
        flow["edges"] = [flow["edges"][-1], {"from": first["id"], "port": "result", "to": "next", "input": "images"}]
        plan = self.call("workflow.plan", flow=flow, desktop=str(self.out), entry_ids=self.ids, concurrency=1)
        self.call("workflow.start", plan_id=plan["plan_id"])
        self.assertTrue(self.done.wait(15))
        self.assertEqual(self.events[-1]["payload"]["status"], "completed", self.events[-3:])
        paths = {Path(f).suffix: Path(f) for f in plan["outputs"]}
        self.assertLessEqual(paths[".jpg"].stat().st_size, 10240)
        with Image.open(paths[".jpg"]) as compressed, Image.open(paths[".png"]) as downstream:
            self.assertEqual(compressed.size, downstream.size)
            self.assertLess(compressed.width, 450)
            self.assertNotEqual(compressed.convert("RGB").tobytes(), downstream.convert("RGB").tobytes())

    def test_cancel_during_search_writes_nothing(self):
        checks = iter([False, False, True])
        output = BytesIO()
        with self.assertRaises(InterruptedError):
            encode_image(noise(), output, "jpg", {**options(min_quality=75, allow_shrink=True), "quality": 85},
                         {}, [], lambda: next(checks))
        self.assertEqual(output.tell(), 0)
