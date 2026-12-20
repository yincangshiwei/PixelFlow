"""A01、A07 混合批次与逐项提交保护。"""
from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
from PIL import Image, ExifTags

from engine.adapters.materials import Materials
from engine.domain.output import OutputPolicy
from engine.features.organize import analyze, execute, normalize_archive, normalize_rename, rename_stems, undo


def proceed(done, total):
    pass


def first_only(done, total):
    if done:
        raise InterruptedError


class OrganizeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.out = self.root / "output"
        self.materials = Materials(self.root / "data")

    def image(self, label, size=(31, 25), **kwargs):
        path = self.root / label
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, "navy").save(path, **kwargs)
        return path

    def inputs(self, *paths):
        result = self.materials.add([str(p) for p in paths], lambda value: value)
        self.assertFalse(result["skipped"])
        self.sources = self.materials.select([row["entry_id"] for row in result["entries"]])
        return self.sources

    def plan(self, tool="rename", *, pending=None, policy=None, **options):
        self.options = options if policy is not None else {"destination": str(self.out), **options}
        self.tool, self.policy = tool, policy
        return analyze(tool, self.sources, self.options, proceed, self.materials, pending, policy)

    def run_plan(self, rows, progress=proceed):
        return execute(self.tool, rows, self.options, progress, self.materials, None, self.policy)

    def table(self, *rows):
        path = self.root / "names.xlsx"
        table = Workbook()
        table.active.append(["匹配", "值"])
        for row in rows:
            table.active.append(row)
        table.save(path)
        table.close()
        return str(path)

    def test_same_rules_in_standalone_and_workflow_preserve_raw_bytes(self):
        paths = [self.image("A/T01_01.JPG"), self.image("B/H-01.png"),
                 self.image("B/T01_02.jpg"), self.image("A/H_02.jpg")]
        self.inputs(*paths)
        options = dict(template="{folder}-{prefix}-{n}-{name}", group="prefix", digits=2, start=0,
                       position=0, delete=1, insert="x", pattern=r".*[_-](\d+)$", replacement=r"第\1张")
        expected = ["A-T01-00-第01张", "B-H-00-第01张", "B-T01-01-第02张", "A-H-01-第02张"]
        self.assertEqual(rename_stems(paths, options), expected)
        rows = self.plan(**options)
        self.assertFalse(self.out.exists())
        self.assertEqual([Path(row["path"]).stem for row in rows], expected)
        written = self.run_plan(rows)
        self.assertEqual([row["path"] for row in written], [row["path"] for row in rows])
        for original, row in zip(paths, written):
            self.assertTrue(row["done"])
            self.assertNotIn("change", row)
            self.assertEqual(Path(row["path"]).suffix, original.suffix)
            self.assertEqual(Path(row["path"]).read_bytes(), original.read_bytes())
        self.assertEqual(rename_stems(paths, dict(template="{n}", group="folder")), ["001", "001", "002", "002"])
        self.assertEqual(rename_stems(paths[:1], dict(template="{original}-{name}", position=1, delete=2,
                                                       insert="new", pattern="new", replacement="NEW")),
                         ["T01_01-TNEW_01"])

    def test_default_prefix_uses_original_stem_and_matches_legacy_rules(self):
        paths = [self.image("A/海边_傍晚.JPG"), self.image("B/雪山-远景.png"), self.image("A/海边 日落.png"),
                 self.image("B/雪山.jpg"), self.image("B/海边　清晨.jpg")]
        self.inputs(*paths)
        legacy = {"template": "{sku}_{n}", "group": "sku"}
        current = {"template": "{prefix}_{n}", "group": "prefix"}
        self.assertEqual(normalize_rename(legacy), normalize_rename(current))
        self.assertEqual(legacy, {"template": "{sku}_{n}", "group": "sku"})
        expected = ["海边_001", "雪山_001", "海边_002", "雪山_002", "海边_003"]
        for options in (legacy, current):
            self.assertEqual(rename_stems(paths, options), expected)
            self.assertEqual([Path(row["path"]).stem for row in self.plan(**options)], expected)
        self.assertEqual(rename_stems(paths, {"template": "{n}", "group": "prefix"}),
                         ["001", "001", "002", "002", "003"])
        self.assertEqual(rename_stems(paths[:2], {"template": "{prefix}_{n}"}), ["海边_001", "雪山_002"])
        self.assertEqual(rename_stems(["sku-1.JPG"], {"template": "sku_{sku}_{prefix}"}), ["sku_sku_sku"])

    def test_long_legacy_prefix_template_preserves_its_original_length_budget(self):
        old = "{sku}" * 102 + "_a"
        self.assertEqual(len(old), 512)
        current = normalize_rename({"template": old})
        self.assertEqual(current["template"], "{prefix}" * 102 + "_a")
        self.assertEqual(normalize_rename(current), current)
        self.assertEqual(rename_stems(["X-01.jpg"], current), ["X" * 102 + "_a"])
        for options in ({"template": "x" * 513}, {"template": old + "x"},
                        {"template": current["template"] + "x"}, {"insert": current["template"]}):
            with self.assertRaisesRegex(ValueError, "命名参数无效"):
                normalize_rename(options)

    def test_literal_prefix_separator_and_segment_keep_original_source_bytes(self):
        paths = [self.image("A/草稿.+春日.+01.png"), self.image("B/预览.+秋日.+02.JPG"),
                 self.image("B/定稿.+春日.+03.jpg"), self.image("A/定稿.+秋日.PNG")]
        self.inputs(*paths)
        options = dict(template="{prefix}-{n}", prefix_separator=".+", prefix_part=2, group="prefix", digits=2)
        expected = ["春日-01", "秋日-01", "春日-02", "秋日-02"]
        self.assertEqual(rename_stems(paths, options), expected)
        rows = self.plan(policy=OutputPolicy("custom", str(self.out)), **options)
        self.assertFalse(self.out.exists())
        for path, row, stem in zip(paths, self.run_plan(rows), expected, strict=True):
            self.assertTrue(row["done"])
            target = self.out / "PixelFlow_output" / (stem + path.suffix)
            self.assertEqual(row["path"], str(target))
            self.assertEqual(target.read_bytes(), path.read_bytes())
        self.assertEqual(rename_stems(["假期 上海.浦东.png"], {
            "template": "{prefix}", "prefix_separator": " ", "prefix_part": 2}), ["上海.浦东"])
        self.assertEqual(rename_stems(["v1.2.3.png"], {
            "template": "{prefix}", "prefix_separator": ".", "prefix_part": 3}), ["3"])

    def test_prefix_missing_empty_and_whitespace_segments_only_block_affected_rows(self):
        paths = [self.image("A--海边--01.png"), self.image("A----02.png"), self.image("B--   --03.png"),
                 self.image("未分段.png"), self.image("B--.png"), self.image("C--海边--04.png")]
        self.inputs(*paths)
        options = dict(template="{prefix}_{n}", prefix_separator="--", prefix_part=2, group="prefix")
        rows = self.plan(**options)
        self.assertEqual([Path(r["path"]).stem for r in (rows[0], rows[-1])], ["海边_001", "海边_002"])
        for row in rows[1:-1]:
            self.assertIn("未找到指定的文件名片段", row["error"])
        with self.assertRaises(ValueError):
            self.run_plan(rows)
        self.assertFalse(self.out.exists())
        with self.assertRaisesRegex(ValueError, "未找到指定的文件名片段"):
            rename_stems(paths, {**options, "template": "{n}"})
        self.assertEqual(rename_stems(paths, {**options, "template": "{original}"}), [p.stem for p in paths])
        self.assertEqual(rename_stems(["A--B.jpg"], {"template": "{prefix}", "prefix_part": 3}), ["B"])
        self.assertEqual(rename_stems(["A----B.jpg"], {**options, "prefix_part": 3}), ["B_001"])
        with self.assertRaisesRegex(ValueError, "未找到指定的文件名片段"):
            rename_stems(["_01.jpg"], {"template": "{prefix}"})
        with self.assertRaisesRegex(ValueError, "未找到指定的文件名片段"):
            rename_stems(["A--B.jpg"], {"template": "{prefix}", "prefix_part": 2})

    def test_prefix_rejects_invalid_separator_or_segment_and_unsafe_result(self):
        self.assertEqual(normalize_rename({})["prefix_separator"], "")
        self.assertEqual(normalize_rename({})["prefix_part"], 1)
        self.assertEqual(normalize_rename({"prefix_separator": "🌊" * 32, "prefix_part": 255})["prefix_part"], 255)
        for value in (None, 0, "x" * 33, "目录/分隔", "a\\b", "\t", "\n", "\0", "\x7f", "\x85"):
            with self.assertRaises(ValueError, msg=repr(value)):
                normalize_rename({"prefix_separator": value})
        for value in (0, -1, 256, 1.5, True, "2", None):
            with self.assertRaises(ValueError, msg=repr(value)):
                normalize_rename({"prefix_part": value})
        for path in ("CON_1.png", ".._2.jpg"):
            with self.assertRaises(ValueError, msg=path):
                rename_stems([path], {"template": "{prefix}"})

    def test_excel_ambiguity_missing_blank_and_exact_path(self):
        paths = [self.image("A/a.jpg"), self.image("B/a.jpg"), self.image("A/b.png"),
                 self.image("A/c.1.png"), self.image("A/d.png"), self.image("A/e.png")]
        self.inputs(*paths)
        path = self.table(("a.jpg", "相同"), ("b", "一"), ("B", "二"), ("c.1", "001"), ("d", None))
        rows = self.plan(template="{excel}", excel_file=path)
        for row in rows[:3]:
            self.assertIn("不唯一", row["error"])
        self.assertEqual(Path(rows[3]["path"]).name, "001.png")
        self.assertIn("为空", rows[4]["error"])
        self.assertIn("未匹配", rows[5]["error"])
        with self.assertRaises(ValueError):
            self.run_plan(rows)
        self.assertFalse(self.out.exists())
        self.table(*[(str(p), f"新-{i}{p.suffix}") for i, p in enumerate(paths)])
        rows = self.plan(template="{excel}", excel_file=path)
        self.assertEqual([Path(row["path"]).stem for row in rows], [f"新-{i}" for i in range(len(paths))])
        self.table(("改", "已修改"))
        with self.assertRaisesRegex(ValueError, "表格已变化"):
            self.run_plan(rows)
        self.assertFalse(self.out.exists())

    def test_rename_never_expands_arbitrary_fields_or_paths(self):
        self.inputs(self.image("a.png"), self.image("b.png"))
        for invalid in ("../bad", "CON", "NUL.a", "evil:stream", "a\\b", "a.", "a ", "😀" * 130):
            rows = self.plan(template=invalid)
            self.assertTrue(all(r.get("error") for r in rows), invalid)
        for options in ({"template": ""}, {"template": "{name.__class__}"}, {"position": -1}, {"start": True},
                        {"digits": 9}, {"pattern": "("}, {"replacement": r"\2", "pattern": "(x)"},
                        {"in_place": True}, {"template": "{excel}", "excel_file": "a.xlsx"}):
            with self.assertRaises(ValueError, msg=repr(options)):
                normalize_rename(options)
        self.assertFalse(self.out.exists())
        rows = self.plan(template="同名")
        self.assertTrue(all("重名" in r["error"] for r in rows))
        self.assertFalse(self.out.exists())
        self.assertEqual(rename_stems(["一.jpg"], {"template": "{n}", "pattern": "(", "excel_file": "ignored"}),
                         ["001"])

    def test_regex_rejects_nested_backtracking_but_allows_common_groups(self):
        self.inputs(self.image("A-11.png"))
        for pattern in (r"(a+)+$", r"(a|aa)*$", r"(a?){999999999}", r"(?:(.*)a)+"):
            with self.assertRaisesRegex(ValueError, "嵌套"):
                normalize_rename({"pattern": pattern})
            with self.assertRaisesRegex(ValueError, "嵌套"):
                self.plan("archive", rule="filename", pattern=pattern)
        self.assertEqual(rename_stems(["A-11.png"], {
            "template": "{name}", "pattern": r"^(?:[A-Z]+-)?(?P<code>\d+)$",
            "replacement": r"SKU\g<code>"}), ["SKU11"])

    def test_rename_in_place_cancel_and_undo_preserve_id_and_protect_both_paths(self):
        originals = [self.image("a.png"), self.image("b.png")]
        self.inputs(*originals)
        before = [p.read_bytes() for p in originals]
        rows = self.plan(in_place=True)
        first, second = self.run_plan(rows, first_only)
        changed = Path(first["path"])
        self.assertTrue(second["cancelled"])
        self.assertFalse(originals[0].exists())
        self.assertEqual(originals[1].read_bytes(), before[1])
        self.assertEqual(changed.read_bytes(), before[0])
        self.assertEqual(self.materials.select([first["entry_id"]])[0].path, str(changed))
        originals[0].write_bytes(b"new")
        blocked, = undo([first], proceed, self.materials, None)
        self.assertIn("error", blocked)
        self.assertTrue(blocked["reverting"])
        self.assertTrue(blocked["attempted"])
        self.assertEqual(originals[0].read_bytes(), b"new")
        self.assertTrue(changed.is_file())
        originals[0].unlink()
        restored, = undo([first], proceed, self.materials, None)
        self.assertEqual(restored["change"]["path"], str(originals[0]))
        self.assertEqual(originals[0].read_bytes(), before[0])
        self.assertFalse(changed.exists())
        self.assertEqual(self.materials.select([first["entry_id"]])[0].path, str(originals[0]))

    def test_undo_checks_external_changes_and_partial_failures(self):
        a, b = self.image("a.png"), self.image("b.png")
        self.inputs(a, b)
        rows = self.run_plan(self.plan(in_place=True))
        Path(rows[0]["path"]).write_bytes(b"modified")
        failed, restored = undo(rows, proceed, self.materials, None)
        self.assertIn("error", failed)
        self.assertNotIn("change", failed)
        self.assertEqual(Path(failed["source"]).read_bytes(), b"modified")
        self.assertFalse(a.exists())
        self.assertTrue(restored["done"])
        self.assertTrue(b.exists())

    def test_in_place_guards_before_any_change(self):
        self.inputs(self.image("a.png"))
        self.assertIn("未完成", self.plan(in_place=True, pending=lambda p: True)[0]["error"])
        with patch.object(self.materials, "is_temporary", return_value=True):
            self.assertIn("临时", self.plan(in_place=True)[0]["error"])
        noop, = self.run_plan(self.plan(template="{name}", in_place=True))
        self.assertTrue(noop["unchanged"])
        self.assertNotIn("change", noop)
        with self.assertRaises(ValueError):
            self.plan("archive", in_place=True)

    def test_archive_date_error_and_real_format(self):
        nested = Image.Exif()
        nested[ExifTags.IFD.Exif] = {ExifTags.Base.DateTimeOriginal: "2024:02:29 12:00:00"}
        flat = Image.Exif()
        flat[ExifTags.Base.DateTimeOriginal] = "2026:10:01 08:10:30"
        invalid = Image.Exif()
        invalid[ExifTags.Base.DateTimeOriginal] = "2025:02:29 10:20:30"
        paths = [self.image("a.jpg", exif=nested), self.image("b.png", exif=flat),
                 self.image("c.png", exif=invalid), self.image("d.jpg", format="PNG")]
        broken = self.root / "e.jpg"
        broken.write_bytes(b"x")
        self.inputs(*paths, broken)
        rows = self.plan("archive", rule="date")
        self.assertEqual([Path(r["path"]).parent.name for r in rows],
                         ["2024-02-29", "2026-10-01", "待整理", "待整理", "待整理"])
        self.assertEqual([bool(r.get("warning")) for r in rows], [False, False, True, True, True])
        self.assertEqual([Path(r["path"]).parent.name for r in self.plan("archive", rule="format")],
                         ["JPEG", "PNG", "PNG", "PNG", "待整理"])
        for row in self.run_plan(rows):
            self.assertEqual(Path(row["path"]).read_bytes(), Path(row["source"]).read_bytes())

    def test_archive_oriented_size_and_collision_numbering(self):
        rotated = Image.Exif()
        rotated[ExifTags.Base.Orientation] = 6
        self.inputs(self.image("A/a.jpg", exif=rotated), self.image("B/a.jpg", exif=rotated),
                    self.image("b.tiff", exif=rotated), self.image("c.png"), self.image("d.png", (28, 28)))
        existing = self.out / "竖图" / "25x31" / "a.jpg"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"existing")
        rows = self.plan("archive", rule="orientation", secondary="size")
        relative = [Path(r["path"]).relative_to(self.out).as_posix() for r in rows]
        self.assertEqual(relative, ["竖图/25x31/a_1.jpg", "竖图/25x31/a_2.jpg", "竖图/25x31/b.tiff",
                                    "横图/31x25/c.png", "方图/28x28/d.png"])
        self.assertTrue(all(row["done"] for row in self.run_plan(rows)))
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertFalse(list(self.out.rglob(".pixelflow-*")))

    def test_archive_filename_missing_and_invalid_folder(self):
        self.inputs(self.image("A_1.png"), self.image("B-42.png"), self.image("ok.png"), self.image("CON_1.png"))
        with patch("engine.features.organize.Image.open", side_effect=AssertionError):
            rows = self.plan("archive", rule="filename", pattern=r"^([A-Z]+)[-_]\d+$")
        self.assertEqual([Path(r["path"]).parent.name for r in rows], ["A", "B", "待整理", "待整理"])
        self.assertFalse(self.out.exists())
        with self.assertRaises(ValueError):
            self.plan("archive", rule="filename", pattern="(")
        with self.assertRaises(ValueError):
            self.plan("archive", rule="../other")
        with self.assertRaises(ValueError):
            self.plan("archive", destination=str(self.out / ".." / "outside"))

    def test_archive_preset_validates_inactive_fields_without_opening_files(self):
        self.assertEqual(normalize_archive({}), {"rule": "date", "secondary": "", "pattern": r"^[^_\s-]+"})
        self.assertEqual(normalize_archive({"pattern": ""})["pattern"], "")
        for invalid in (None, {"rule": "unknown"}, {"secondary": "date"}, {"pattern": "\0"},
                        {"pattern": False}, {"pattern": "x" * 513}, {"secondary": "filename", "pattern": ""},
                        {"rule": "filename", "pattern": "("}, {"destination": str(self.out)}, {"in_place": True}):
            with self.assertRaises(ValueError, msg=repr(invalid)):
                normalize_archive(invalid)

    def test_shared_policy_keeps_import_tree_before_archive_and_rename(self):
        originals = [self.image("input/A/album/a.png"), self.image("input/B/album/a.png")]
        self.inputs(self.root / "input")
        desktop = OutputPolicy("desktop", str(self.out))
        rows = self.plan("archive", rule="format", secondary="orientation", policy=desktop)
        self.assertFalse(self.out.exists())
        expected = {self.out / "PixelFlow_output" / d / "album/PNG/横图/a.png" for d in ("A", "B")}
        self.assertEqual({Path(row["path"]) for row in rows}, expected)
        self.assertTrue(all(row["done"] for row in self.run_plan(rows)))
        custom = OutputPolicy("custom", str(self.out), auto_subfolder=False)
        rows = self.plan(policy=custom, template="副本")
        self.assertEqual({Path(row["path"]) for row in rows}, {self.out / d / "album/副本.png" for d in ("A", "B")})
        for row in self.run_plan(rows):
            self.assertTrue(row["done"])
            self.assertEqual(Path(row["path"]).read_bytes(), Path(row["source"]).read_bytes())
        flat = replace(custom, keep_structure=False)
        self.assertTrue(all("重名" in row["error"] for row in self.plan(policy=flat, template="副本")))
        rows = self.plan("archive", rule="format", policy=flat)
        self.assertEqual([Path(r["path"]) for r in rows], [self.out / "PNG/a.png", self.out / "PNG/a_1.png"])
        self.assertTrue(all(p.is_file() for p in originals))

    def test_source_policy_uses_each_parent_without_renaming_or_overwriting(self):
        originals = [self.image("input/A/album/a.png"), self.image("input/B/album/a.png")]
        self.inputs(self.root / "input")
        copy = OutputPolicy("copy")
        self.assertTrue(all("已存在" in row["error"] for row in self.plan(policy=copy, template="{name}")))
        rows = self.plan(policy=copy, template="副本")
        self.assertEqual({Path(r["path"]) for r in rows}, {p.with_name("副本.png") for p in originals})
        conflict = Path(rows[0]["path"])
        conflict.write_bytes(b"occupied")
        failed, copied = self.run_plan(rows)
        self.assertIn("error", failed)
        self.assertEqual(conflict.read_bytes(), b"occupied")
        self.assertTrue(copied["done"])
        self.assertNotIn("change", copied)
        self.assertEqual(Path(copied["path"]).read_bytes(), Path(copied["source"]).read_bytes())
        existing = self.image("input/A/album/PNG/a.png", size=(1, 1))
        before = existing.read_bytes()
        rows = self.plan("archive", policy=copy, rule="format")
        self.assertEqual({Path(r["path"]) for r in rows}, {
            existing.with_name("a_1.png"), originals[1].parent / "PNG/a.png"})
        for row in self.run_plan(rows):
            self.assertTrue(row["done"])
            self.assertEqual(Path(row["path"]).read_bytes(), Path(row["source"]).read_bytes())
        self.assertEqual(existing.read_bytes(), before)
        self.assertTrue(all(p.is_file() for p in originals))

    def test_source_policy_rechecks_temporary_materials_and_scopes_writes(self):
        source = self.image("input/a.png")
        self.inputs(source)
        copy = OutputPolicy("copy")
        for tool in ("rename", "archive"):
            rows = self.plan(tool, policy=copy)
            with patch.object(self.materials, "is_temporary", return_value=True):
                self.assertIn("临时", self.run_plan(rows)[0]["error"])
                self.assertIn("临时", self.plan(tool, policy=copy)[0]["error"])
                self.assertFalse(Path(rows[0]["path"]).exists())
                public = self.plan(tool, policy=OutputPolicy("custom", str(self.out)))
                self.assertTrue(self.run_plan(public)[0]["done"])
            rows = self.plan(tool, policy=copy)
            rows[0]["path"] = str(self.root / "outside/escape.png")
            self.assertIn("error", self.run_plan(rows)[0])
            self.assertFalse((self.root / "outside").exists())
        cache = self.image(self.materials.extractor.cache / "cached.png")
        self.inputs(cache)
        self.assertIn("临时", self.plan(policy=copy)[0]["error"])

    def test_archive_policy_cancels_during_numbering_and_blocks_changed_sources_before_mkdir(self):
        source = self.image("input/a.png")
        self.inputs(source)
        existing = self.image("input/PNG/a.png", size=(1, 1))
        before = existing.read_bytes()
        calls = 0

        def cancel_while_numbering(done, total):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise InterruptedError

        with self.assertRaises(InterruptedError):
            analyze("archive", self.sources, {"rule": "format"}, cancel_while_numbering,
                    self.materials, None, OutputPolicy("copy"))
        self.assertEqual(existing.read_bytes(), before)
        self.assertFalse(existing.with_name("a_1.png").exists())
        rows = self.plan("archive", rule="format", policy=OutputPolicy("desktop", str(self.out)))
        source.write_bytes(b"modified")
        self.assertIn("error", self.run_plan(rows)[0])
        self.assertFalse(self.out.exists())

    def test_shared_policy_blocks_mixed_output_modes_and_unsafe_paths(self):
        source = self.image("input/a.png")
        self.inputs(source)
        safe = OutputPolicy("custom", str(self.out))
        rows = self.plan(policy=safe)
        for policy, options in (
                (safe, {"in_place": True}), (safe, {"in_place": False}), (safe, {"destination": str(self.out)}),
                (OutputPolicy("overwrite"), {}), (replace(safe, file_overwrite=True), {}),
                (OutputPolicy("copy", file_overwrite=True), {}), (OutputPolicy("copy", str(self.out)), {}),
                (OutputPolicy("desktop"), {}), (OutputPolicy("custom", "relative"), {}),
                (OutputPolicy("custom", str(self.out / "../unsafe")), {}), ({"mode": "copy"}, {})):
            with self.subTest(policy=policy, options=options):
                with self.assertRaises(ValueError):
                    analyze("rename", self.sources, options, proceed, self.materials, None, policy)
                with self.assertRaises(ValueError):
                    execute("rename", rows, options, proceed, self.materials, None, policy)
        self.sources = [replace(self.sources[0], relative_path="../outside/a.png")]
        for tool in ("rename", "archive"):
            self.assertIn("error", self.plan(tool, policy=safe)[0])
        self.assertTrue(source.is_file())
        self.assertFalse(self.out.exists())

    def test_shared_policy_reserves_folders_that_conflict_with_other_targets(self):
        self.image("input/a.png")
        self.image("input/PNG/a.png/b.png")
        self.inputs(self.root / "input")
        policy = OutputPolicy("custom", str(self.out), auto_subfolder=False)
        rows = self.plan("archive", policy=policy, rule="format")
        self.assertEqual({Path(r["path"]) for r in rows},
                         {self.out / "PNG/a_1.png", self.out / "PNG/a.png/PNG/b.png"})
        self.assertTrue(all(row["done"] for row in self.run_plan(rows)))
        self.image("second/a.png")
        self.image("second/副本.png/b.png")
        self.inputs(self.root / "second")
        other = replace(policy, root_dir=str(self.root / "renamed"))
        rows = self.plan(policy=other, template="副本")
        self.assertIn("重名", next(row for row in rows if Path(row["source"]).name == "a.png")["error"])
        with self.assertRaises(ValueError):
            self.run_plan(rows)
        self.assertFalse((self.root / "renamed").exists())

    def test_occupancy_and_source_changes_after_preview(self):
        a, b = self.image("a.png"), self.image("b.png")
        self.inputs(a, b)
        rows = self.plan("archive", rule="format")
        conflict = Path(rows[0]["path"])
        conflict.parent.mkdir(parents=True)
        conflict.write_bytes(b"another")
        b.write_bytes(b"modified")
        result = self.run_plan(rows)
        self.assertTrue(all(r.get("error") and not r.get("done") for r in result))
        self.assertEqual(conflict.read_bytes(), b"another")
        self.assertFalse(Path(rows[1]["path"]).exists())
        self.assertEqual(b.read_bytes(), b"modified")
        self.assertTrue(a.is_file())
        self.assertFalse(list(self.out.rglob(".pixelflow-*")))

    def test_cancel_while_analyzing_does_not_create_directories(self):
        self.inputs(self.image("a.png"), self.image("b.png"))
        with self.assertRaises(InterruptedError):
            analyze("archive", self.sources, {"destination": str(self.out)}, first_only, self.materials, None)
        self.assertFalse(self.out.exists())

    def test_cancel_inside_copy_removes_temporary_file_and_preserves_source(self):
        source = self.image("big.bmp", size=(1200, 900))
        before = source.read_bytes()
        self.inputs(source)
        calls = 0

        def during_copy(done, total):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise InterruptedError

        row, = self.run_plan(self.plan(), during_copy)
        self.assertTrue(row["cancelled"])
        self.assertFalse(Path(row["path"]).exists())
        self.assertFalse(list(self.out.rglob(".pixelflow-*")))
        self.assertEqual(source.read_bytes(), before)
