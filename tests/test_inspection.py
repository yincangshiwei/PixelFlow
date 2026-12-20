"""质检与信息表共用同一批源图，断言实际像素、工作簿内容和提交行为。"""
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from openpyxl import load_workbook
from openpyxl.worksheet._writer import ALL_TEMP_FILES
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from core.image_io import load_image
from core.metadata_utils import encode_xp_string
from engine.adapters.state import current_version
from engine.domain.output import OutputPolicy, OutputSource
from engine.features import inspection


def tick(done, total):
    pass


class InspectionCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.out = self.root / "交付"
        self.out.mkdir()

    def add(self, name, payload, **kwargs):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        if isinstance(payload, bytes):
            path.write_bytes(payload)
        else:
            payload.save(path, **kwargs)
        return OutputSource(name, str(path), source_version=current_version(path))

    def check(self, sources, **options):
        return inspection.analyze("check", sources, options, tick)

    def report(self, sources, **options):
        rows = inspection.analyze("info", sources, options, tick)
        path = inspection.export(rows, options, str(self.out), tick)
        book = load_workbook(path)
        self.addCleanup(book.close)
        return rows, book.active

    def test_invalid_options(self):
        src = self.add("a.png", Image.new("RGB", (12, 16)))
        for opts in ({"min_width": -1}, {"max_height": True}, {"tolerance": 101}, {"ratio_w": 2},
                     {"min_kb": 10, "max_kb": 9}, {"alpha": "1"}, {"formats": "png"},
                     {"formats": ["png", "[A]"]}, {"unlisted": True}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.check([src], **opts)
        for opts in ({"columns": []}, {"columns": ["width"]}, {"columns": ["path", "bad"]},
                     {"columns": ["name", "name"]}, {"basename": "../报告"}, {"basename": "CON"}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                inspection.analyze("info", [src], opts, tick)
        with self.assertRaises(ValueError):
            inspection.analyze("check", [], {}, tick)
        self.assertFalse(list(self.out.iterdir()))

    def test_mixed_batch_decodes_content_and_reports_every_violation(self):
        exif = Image.Exif()
        exif[274] = 6
        png = Image.new("RGBA", (48, 48), (1, 2, 3, 255))
        broken = self.add("坏.jpg", b"X")
        good = self.add("正常.png", png)
        opaque = self.add("相机.JPG", Image.new("RGB", (96, 48)), exif=exif)
        png.putpixel((0, 0), (1, 2, 3, 254))
        disguised = self.add("伪装.jpg", png.resize((32, 88)), format="PNG", compress_level=0)
        sources = [good, broken, disguised, opaque]
        before = [Path(s.path).read_bytes() for s in sources]
        defaults = self.check(sources)
        self.assertEqual([bool(r["error"]) for r in defaults], [False, True, False, False])
        self.assertEqual(defaults[2]["format"], "PNG")
        self.assertEqual((defaults[3]["width"], defaults[3]["height"]), (48, 96))
        mixed = self.check(sources, min_width=48, max_height=48, ratio_w=1, ratio_h=1,
                           max_kb=1, alpha="opaque", formats=["jpeg", "PNG"])
        self.assertEqual(mixed[0]["issues"], [])
        self.assertTrue(mixed[1]["error"])
        self.assertEqual(mixed[2]["issues"], ["宽度不足", "高度超限", "体积超限", "宽高比不符", "含透明像素"])
        self.assertEqual(mixed[3]["issues"], ["高度超限", "宽高比不符"])
        self.assertEqual(self.check([disguised], formats=["jpg"])[0]["issues"], ["格式不符"])
        self.assertEqual([Path(s.path).read_bytes() for s in sources], before)

    def test_transparency_is_content_not_presence_of_alpha_or_a_palette_index(self):
        palette = Image.new("P", (14, 12), color=1)
        palette.putpalette([0, 0, 0, 240, 30, 0])
        full = self.add("调色板.png", palette, transparency=0)
        palette.putpixel((0, 0), 0)
        hole = self.add("含透明色.png", palette, transparency=0)
        blank = self.add("空.png", Image.new("RGBA", (8, 6)))
        rgba = self.add("白.png", Image.new("RGBA", (8, 6), "white"))
        partial = self.add("半透明.png", Image.new("LA", (8, 6), (128, 128)))
        group = [full, hole, blank, rgba, partial]
        want = self.check(group, alpha="transparent")
        self.assertEqual([r["alpha"] for r in want], ["opaque", "transparent", "empty", "opaque", "transparent"])
        self.assertEqual([r["issues"] for r in want], [["没有透明像素"], [], ["整图全透明"], ["没有透明像素"], []])
        self.assertEqual([bool(r["issues"]) for r in self.check(group, alpha="visible")],
                         [False, False, True, False, False])

    def test_exact_ratio_and_inclusive_tolerance(self):
        sizes = [95, 94, 105, 106, 100]
        sources = [self.add(f"{w}.png", Image.new("RGB", (w, 100))) for w in sizes]
        result = self.check(sources, ratio_w=1, ratio_h=1, tolerance=5)
        self.assertEqual([bool(r["issues"]) for r in result], [False, True, False, True, False])
        self.assertEqual([r["issues"] for r in self.check(sources[-1:], ratio_w=3, ratio_h=3)], [[]])

    def test_changed_missing_and_invalid_do_not_block_the_rest(self):
        dead = self.add("不在.png", b"x")
        stale = self.add("过期.png", b"x")
        bad = self.add("坏.png", b"bad")
        good = self.add("有效.png", Image.new("RGB", (20, 30)))
        Path(dead.path).unlink()
        Path(stale.path).write_bytes(b"changed now")
        sources = [stale, dead, bad, good]
        result = self.check(sources)
        self.assertEqual([bool(r["error"]) for r in result], [True, True, True, False])
        rows, sheet = self.report(sources, columns=["name", "width", "error"])
        self.assertEqual([sheet.cell(i, 2).value for i in range(2, 6)], [None, None, None, 20])
        self.assertEqual([bool(sheet.cell(i, 3).value) for i in range(2, 6)], [True, True, True, False])
        self.assertEqual([r["name"] for r in rows], [s.entry_id for s in sources])
        _, only = self.report([dead])
        self.assertIn("文件不存在", only.cell(2, 9).value)

    def test_preview_matches_workbook_and_metadata_is_text_even_for_formulas(self):
        text = PngInfo()
        for key, value in {"Author": "摄影", "Title": "=1+1", "Keywords": "图,图,树",
                           "Description": "#N/A", "Copyright": "原创"}.items():
            text.add_text(key, value)
        a = self.add("一/=data.png", Image.new("RGB", (48, 72)), pnginfo=text, dpi=(300, 150))
        b = self.add("二/=data.png", Image.new("RGB", (20, 32)))
        with self.assertRaisesRegex(ValueError, "同名"):
            inspection.analyze("info", [a, b], {"columns": ["name", "width"]}, tick)
        columns = list(inspection.COLUMNS)
        with patch.object(inspection, "load_image", wraps=load_image) as decode:
            rows, sheet = self.report([b, a], columns=columns)
            self.assertEqual(decode.call_count, 2)
        self.assertEqual(sheet.auto_filter.ref, "A1:P3")
        self.assertEqual(sheet.freeze_panes, "B2")
        self.assertEqual([c.value for c in sheet[1]], list(inspection.COLUMNS.values()))
        for n, row in enumerate(rows, 2):
            self.assertEqual([c.value for c in sheet[n]], [row.get(k) or None for k in columns])
        self.assertEqual([c.value for c in sheet[2]][:8], ["=data.png", b.path, "PNG", 20, 32, Path(b.path).stat().st_size, None, None])
        self.assertAlmostEqual(sheet["G3"].value, 300, delta=0.02)
        self.assertAlmostEqual(sheet["H3"].value, 150, delta=0.02)
        self.assertEqual([c.value for c in sheet[3]][8:], ["=1+1", "#N/A", "摄影", "原创", "图; 树", None, None, None])
        self.assertEqual([sheet[k].data_type for k in ("A3", "I3", "J3")], ["s", "s", "s"])
        self.assertEqual(sheet["D3"].data_type, "n")

    def test_missing_dpi_is_not_pillow_fallback_and_oriented_axes_match(self):
        exif = Image.Exif()
        exif[274], exif[40093] = 6, encode_xp_string("张三")
        exif[272] = "Camera A"
        exif[34665] = {36867: "2024:02:29 11:42:01"}
        image = Image.new("RGB", (24, 12))
        missing = self.add("无.jpg", image, exif=exif)
        jfif = self.add("有.jpg", image, exif=exif, dpi=(150, 300))
        exif[296], exif[282], exif[283] = 3, 100, 50
        cm = self.add("厘米.jpg", image, exif=exif)
        columns = ["name", "dpi_x", "dpi_y", "author", "width", "height"]
        _, sheet = self.report([missing, jfif, cm], columns=columns)
        self.assertEqual([c.value for c in sheet[2]], ["无.jpg", None, None, "张三", 12, 24])
        self.assertEqual([c.value for c in sheet[3]], ["有.jpg", 300, 150, "张三", 12, 24])
        self.assertEqual([c.value for c in sheet[4]], ["厘米.jpg", 127, 254, "张三", 12, 24])
        _, shooting = self.report([missing], columns=["name", "date", "model"])
        self.assertEqual([c.value for c in shooting[2]], ["无.jpg", "2024-02-29", "Camera A"])

    def test_metadata_overflow_and_control_characters_are_flagged_without_losing_report(self):
        text = PngInfo()
        text.add_text("Title", "a\x01b")
        text.add_text("Description", "长" * 33000)
        source = self.add("title.png", Image.new("RGB", (1, 1)), pnginfo=text)
        rows, sheet = self.report([source], columns=["name", "title", "description", "error"])
        self.assertTrue(rows[0]["error"])
        self.assertEqual(sheet["B2"].value, "a�b")
        self.assertEqual(len(sheet["C2"].value), 32767)
        self.assertEqual(sheet["D2"].value, rows[0]["error"])

    def test_tiff_missing_resolution_and_automatic_rotation(self):
        exif = Image.Exif()
        exif[274] = 6
        wide = Image.new("RGB", (24, 12))
        missing = self.add("无密度.tiff", wide)
        rotated = self.add("旋转.tiff", wide, exif=exif, dpi=(100, 200))
        square = self.add("方形.tiff", Image.new("RGB", (24, 24)), exif=exif, dpi=(100, 200))
        _, sheet = self.report([missing, rotated, square], columns=["name", "width", "height", "dpi_x", "dpi_y"])
        self.assertEqual([c.value for c in sheet[2]], ["无密度.tiff", 24, 12, None, None])
        self.assertEqual([c.value for c in sheet[3]], ["旋转.tiff", 12, 24, 200, 100])
        self.assertEqual([c.value for c in sheet[4]], ["方形.tiff", 24, 24, 200, 100])

    def test_report_previews_actual_name_and_does_not_redirect_after_confirmation(self):
        existing = self.out / "公开.xlsx"
        existing.write_bytes(b"keep")
        src = self.add("内部文件夹/坏.jpg", b"not an image")
        options = dict(basename="公开.xlsx", destination=str(self.out), columns=["name", "error"])
        preview = inspection.analyze("info", [src], options, tick)
        planned = self.out / "公开_1.xlsx"
        self.assertEqual(preview[0]["report_path"], str(planned))
        self.assertNotIn("内部文件夹", preview[0]["error"])
        planned.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "目标已变化"):
            inspection.export(preview, options, str(self.out), tick)
        self.assertEqual(planned.read_bytes(), b"other")
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertEqual(len(list(self.out.iterdir())), 2)
        retry = inspection.analyze("info", [src], options, tick)
        actual = inspection.export(retry, options, str(self.out), tick)
        self.assertEqual(actual, retry[0]["report_path"])
        self.assertEqual(Path(actual).name, "公开_2.xlsx")

    def test_desktop_policy_aggregates_folders_and_creates_subfolder_only_on_commit(self):
        paths = ["a/item.png", "b/item.png"]
        sources = [replace(self.add(p, Image.new("RGB", (5, 7))), relative_path=p) for p in paths]
        policy = OutputPolicy("desktop", str(self.out))
        options = {"columns": ["path", "width", "height"]}
        preview = inspection.analyze("info", sources, options, tick, policy)
        expected = self.out / "PixelFlow_output" / "PixelFlow.xlsx"
        self.assertEqual(preview[0]["report_path"], str(expected))
        self.assertFalse(expected.parent.exists())
        with self.assertRaises(InterruptedError):
            inspection.export(preview, options, "", Mock(side_effect=InterruptedError), policy)
        self.assertFalse(expected.parent.exists())
        actual = inspection.export(preview, options, "", tick, policy)
        self.assertEqual(actual, str(expected))
        self.assertEqual(list(expected.parent.iterdir()), [expected])
        book = load_workbook(actual, read_only=True)
        try:
            self.assertEqual(list(book.active.values)[1:], [(s.path, 5, 7) for s in sources])
        finally:
            book.close()

    def test_custom_policy_uses_confirmed_folder_and_never_overwrites(self):
        source = self.add("a.png", Image.new("RGB", (5, 7)))
        policy = OutputPolicy("custom", str(self.out), auto_subfolder=False, file_overwrite=True)
        existing = self.out / "清单.xlsx"
        existing.write_bytes(b"keep")
        options = {"basename": "清单"}
        preview = inspection.analyze("info", [source], options, tick, policy=policy)
        expected = self.out / "清单_1.xlsx"
        self.assertEqual(preview[0]["report_path"], str(expected))
        with self.assertRaisesRegex(ValueError, "目标已变化"):
            inspection.export(preview, options, "", tick, replace(policy, auto_subfolder=True))
        self.assertFalse((self.out / "PixelFlow_output").exists())
        self.assertEqual(inspection.export(preview, options, "", tick, policy=policy), str(expected))
        self.assertEqual(existing.read_bytes(), b"keep")
        with self.assertRaisesRegex(ValueError, "目标已变化"):
            inspection.export(preview, options, "", tick, policy)
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_workbook_rejects_source_modes_and_mixed_output_settings(self):
        source = self.add("a.png", Image.new("RGB", (5, 7)))
        valid = OutputPolicy("custom", str(self.out))
        options = {"destination": str(self.out)}
        preview = inspection.analyze("info", [source], {}, tick, valid)
        for policy, opts in ((OutputPolicy("copy"), {}), (OutputPolicy("overwrite"), {}),
                             (replace(valid, root_dir="relative"), {}), (valid, options),
                             (valid, {"destination": ""})):
            with self.subTest(policy=policy, opts=opts):
                with self.assertRaises(ValueError):
                    inspection.analyze("info", [source], opts, tick, policy)
                with self.assertRaises(ValueError):
                    inspection.export(preview, opts, "", tick, policy)
        with self.assertRaises(ValueError):
            inspection.export(preview, {}, str(self.out), tick, valid)
        with self.assertRaises(ValueError):
            inspection.analyze("check", [source], {}, tick, valid)
        self.assertFalse(list(self.out.iterdir()))

    def test_policy_does_not_follow_redirected_subfolder_after_preview(self):
        source = self.add("a.png", Image.new("RGB", (5, 7)))
        policy = OutputPolicy("custom", str(self.out))
        preview = inspection.analyze("info", [source], {}, tick, policy)
        redirect = self.root / "其他目录"
        redirect.mkdir()
        link = self.out / "PixelFlow_output"
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(redirect), str(link))
                self.addCleanup(link.rmdir)
            else:
                link.symlink_to(redirect, target_is_directory=True)
        except PermissionError:
            # 受限沙箱不能创建目录联接，模拟系统返回的真实目录，仍执行目标校验与拒写断言。
            self.enterContext(patch("engine.adapters.output_files.resolved_path", return_value=redirect))
        with self.assertRaisesRegex(ValueError, "重定向"):
            inspection.export(preview, {}, "", tick, policy)
        with self.assertRaisesRegex(ValueError, "重定向"):
            inspection.analyze("info", [source], {}, tick, policy)
        self.assertFalse(list(redirect.iterdir()))

    def test_cancel_stale_and_late_collisions_leave_existing_files_and_clean_up(self):
        src = self.add("a.png", Image.new("RGB", (12, 16)))
        opts = {"basename": "图片信息"}
        target = self.out / "图片信息.xlsx"
        rows = inspection.analyze("info", [src], opts, tick)
        temps = set(ALL_TEMP_FILES)

        def cancel(n, total):
            if n:
                raise InterruptedError()

        with self.assertRaises(InterruptedError):
            inspection.analyze("check", [src], {}, cancel)
        with self.assertRaises(InterruptedError):
            inspection.export(rows, opts, str(self.out), cancel)
        self.assertEqual(set(ALL_TEMP_FILES), temps)
        self.assertFalse(list(self.out.iterdir()))

        def race(n, total):
            if n and not target.exists():
                target.write_bytes(b"external")

        with self.assertRaises(FileExistsError):
            inspection.export(rows, opts, str(self.out), race)
        self.assertEqual(target.read_bytes(), b"external")
        self.assertEqual(list(self.out.iterdir()), [target])
        self.assertEqual(Path(inspection.export(rows, opts, str(self.out), tick)).name, "图片信息_1.xlsx")
        Path(src.path).write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "已变化"):
            inspection.export(rows, opts, str(self.out), tick)
        self.assertEqual(len(list(self.out.iterdir())), 2)
        self.assertEqual(Path(src.path).read_bytes(), b"replacement")
