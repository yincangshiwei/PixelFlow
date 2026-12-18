"""透明图首条路径的行为基线。只使用临时目录与只读规划。"""
from __future__ import annotations

import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import patch

from core.image_io import RAW_EXTS
from engine.application.output_plan import (
    OutputPolicy, OutputSource, build_stem, file_stamp, plan_outputs,
)


class TestBuildStem(unittest.TestCase):
    def test_rename_disabled_keeps_original_stem(self):
        opts = {"enable_rename": False}
        self.assertEqual(build_stem("photo", opts, 5), "photo")

    def test_keep_mode_appends_sequence(self):
        opts = {"enable_rename": True, "prefix_mode": "keep",
                "digits": 3, "start_index": 1}
        self.assertEqual(build_stem("photo", opts, 1), "photo_001")
        self.assertEqual(build_stem("photo", opts, 12), "photo_012")

    def test_custom_prefix(self):
        opts = {"enable_rename": True, "prefix_mode": "custom",
                "prefix": "product", "digits": 4, "start_index": 1}
        self.assertEqual(build_stem("photo", opts, 3), "product_0003")

    def test_custom_prefix_empty_uses_sequence_only(self):
        opts = {"enable_rename": True, "prefix_mode": "custom",
                "prefix": "  ", "digits": 2, "start_index": 1}
        self.assertEqual(build_stem("photo", opts, 7), "07")

    def test_start_index_offsets_sequence(self):
        opts = {"enable_rename": True, "prefix_mode": "custom",
                "prefix": "p", "digits": 3, "start_index": 10}
        self.assertEqual(build_stem("x", opts, 1), "p_010")

    def test_resume_order_is_passed_through(self):
        """续跑沿用原批次序号。"""
        opts = {"enable_rename": True, "prefix_mode": "keep",
                "digits": 3, "start_index": 1}
        self.assertEqual(build_stem("photo", opts, 42), "photo_042")


class OutputPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "输出"
        self.left = self.source("一/样图.png")
        self.right = self.source("二/样图.png")
        self.pair = [self.left, self.right]
        self.flat = OutputPolicy("custom", str(self.out), auto_subfolder=False, keep_structure=False)

    def source(self, relative: str, order: int | None = None) -> OutputSource:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"original")
        return OutputSource(relative, str(path), relative, order=order)

    def test_output_modes_resolve_paths_without_creating_directories(self):
        for mode in ("desktop", "custom", "copy", "overwrite"):
            for subfolder in (True, False):
                for keep in (True, False):
                    for overwrite in (True, False):
                        with self.subTest(mode=mode, subfolder=subfolder, keep=keep, overwrite=overwrite):
                            policy = OutputPolicy(mode, str(self.out), subfolder, keep, overwrite)
                            if mode in ("copy", "overwrite"):
                                self.assertEqual(policy.folder(self.root, "一/图片.png"), self.root)
                                self.assertEqual(policy.overwrite, mode == "overwrite")
                            else:
                                folder = self.out / "PixelFlow_output" if subfolder else self.out
                                self.assertEqual(policy.folder(self.out, None), folder)
                                self.assertEqual(policy.folder(self.out, "图片.png"), folder)
                                expected = folder / "一" if keep else folder
                                self.assertEqual(policy.folder(self.out, "一/图片.png"), expected)
                                self.assertEqual(policy.folder(self.out, r"一\图片.png"), expected)
                                self.assertEqual(policy.overwrite, overwrite)
                            self.assertFalse(self.out.exists())

    def test_copy_uses_every_source_folder_ignoring_hidden_controls(self):
        policy = OutputPolicy("copy", file_overwrite=True)
        targets = plan_outputs(self.pair, policy, {})
        self.assertEqual([Path(t.path) for t in targets], [
            self.root / "一/样图_1.png", self.root / "二/样图_1.png",
        ])
        for item, target in zip(self.pair, targets):
            self.assertFalse(target.overwrite)
            self.assertEqual(target.root, str(Path(item.path).parent))
            self.assertFalse((Path(item.path).parent / "PixelFlow_output").exists())

    def test_source_overwrite_keeps_own_path_and_tracks_exact_versions(self):
        photos = self.pair + [self.source("三/大写.JPEG"), self.source("四/扫描.TIF")]
        targets = plan_outputs(photos, OutputPolicy("overwrite"), {})
        self.assertEqual([t.path for t in targets], [s.path for s in photos])
        self.assertEqual([t.format for t in targets], ["png", "png", "jpg", "tiff"])
        for target in targets:
            self.assertTrue(target.overwrite)
            self.assertEqual(target.path_stamp, file_stamp(target.source))
            self.assertEqual(target.source_stamp, target.path_stamp)
            self.assertIn("写回源图", target.warnings)

    def test_change_extension_keeps_original_and_protects_other_sources(self):
        photo = self.source("一/样图.jpg")
        opts = {"output_format": "png"}
        with self.assertRaisesRegex(ValueError, "目标冲突"):
            plan_outputs([photo, self.left], OutputPolicy("overwrite"), opts)
        target, = plan_outputs([photo], OutputPolicy("overwrite"), opts)
        self.assertEqual(target.path, self.left.path)
        self.assertIn("覆盖已有文件", target.warnings)
        self.assertEqual(Path(photo.path).read_bytes(), b"original")

    def test_desktop_keeps_relative_folders_and_flattens_single_files(self):
        policy = OutputPolicy("desktop", str(self.out))
        targets = plan_outputs([
            self.left, replace(self.right, relative_path="二\\样图.png"),
            replace(self.source("三/单文件.png"), relative_path=None),
        ], policy, {})
        base = self.out / "PixelFlow_output"
        self.assertEqual([Path(t.path) for t in targets], [
            base / "一/样图.png", base / "二/样图.png", base / "单文件.png",
        ])
        self.assertFalse(self.out.exists())

    def test_existing_file_and_in_batch_reservations_follow_original_order(self):
        self.out.mkdir()
        (self.out / "样图.png").touch()
        (self.out / "样图_1.png").touch()
        right, left = plan_outputs(
            [replace(self.right, order=19), replace(self.left, order=7)], self.flat, {},
        )
        self.assertEqual(Path(left.path).name, "样图_2.png")
        self.assertEqual(Path(right.path).name, "样图_3.png")
        self.assertEqual((left.order, right.order), (7, 19))
        self.assertIsNone(left.path_stamp)
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_overwrite_blocks_batch_duplicates_and_custom_source_collisions(self):
        policy = replace(self.flat, file_overwrite=True)
        with self.assertRaisesRegex(ValueError, "目标冲突"):
            plan_outputs(self.pair, policy, {})
        unsafe = replace(policy, root_dir=str(self.root / "二"))
        with self.assertRaisesRegex(ValueError, "目标冲突"):
            plan_outputs([self.right], unsafe, {})
        with self.assertRaisesRegex(ValueError, "目标冲突"):
            plan_outputs(self.pair, unsafe, {})

    def test_all_camera_types_never_use_raw_output_or_change_source(self):
        photos = [self.source(f"相机/{i}{ext.upper()}") for i, ext in enumerate(sorted(RAW_EXTS))]
        for fmt, expected in (("", "png"), ("RAW", "png"), ("cr2", "png"), ("jpeg", "jpg")):
            with self.subTest(fmt=fmt):
                targets = plan_outputs(photos, OutputPolicy("overwrite"), {"_output_format": fmt})
                for target in targets:
                    self.assertEqual(target.format, expected)
                    self.assertNotEqual(target.path, target.source)
                    self.assertEqual(Path(target.path).suffix, "." + expected)
                    self.assertIsNone(target.path_stamp)
                    self.assertTrue(any("RAW" in note for note in target.warnings))

    def test_matting_uses_final_stem_and_reserves_both_files(self):
        self.out.mkdir()
        (self.out / "样图.png").touch()
        (self.out / "样图_1_matted.png").touch()
        opts = {"enable_matting": True, "keep_matting": True}
        a, b = plan_outputs([self.left, self.source("二/样图_1_matted_1.png")], self.flat, opts)
        self.assertEqual(Path(a.path).name, "样图_1.png")
        self.assertEqual(Path(a.extra).name, "样图_1_matted_1.png")
        self.assertEqual(Path(b.path).name, "样图_1_matted_1_1.png")
        self.assertEqual(Path(b.extra).name, "样图_1_matted_1_1_matted.png")
        disabled, = plan_outputs([self.left], self.flat, {"keep_matting": True})
        self.assertIsNone(disabled.extra)

    def test_matting_never_overwrites_a_different_input(self):
        opts = {"enable_matting": True, "keep_matting": True}
        other = self.source("一/样图_matted.png")
        with self.assertRaisesRegex(ValueError, "目标冲突"):
            plan_outputs([self.left, other], OutputPolicy("overwrite"), opts)
        item, = plan_outputs([self.left], OutputPolicy("overwrite"), opts)
        self.assertEqual(item.extra_stamp, file_stamp(other.path))
        self.assertIn("覆盖已有透明副本", item.warnings)

    def test_retry_keeps_frozen_order_format_paths_and_versions(self):
        opts = {"enable_rename": True, "digits": 3, "prefix": "序", "start_index": 10,
                "_output_format": "", "output_format": "png"}
        photo = self.source("三/图.jpg", order=42)
        target, = plan_outputs([photo], self.flat, opts)
        opts.update(prefix="已编辑", _output_format="png")
        self.out.mkdir()
        Path(target.path).touch()
        self.assertEqual(Path(target.path).name, "序_051.jpg")
        self.assertIsNone(target.path_stamp)
        self.assertNotEqual(target.path_stamp, file_stamp(target.path))
        with self.assertRaises(FrozenInstanceError):
            target.order = 3

    def test_case_rules_are_applied_to_in_batch_paths(self):
        names = [self.source("一/Test.png"), self.source("二/test.png")]
        a, b = plan_outputs(names, self.flat, {}, key=lambda p: str(p).casefold())
        self.assertEqual(Path(a.path).name, "Test.png")
        self.assertEqual(Path(b.path).name, "test_1.png")
        _, other = plan_outputs(names, self.flat, {}, key=str)
        self.assertEqual(Path(other.path).name, "test.png")

    def test_avoids_reserved_directory_names(self):
        policy = replace(self.flat, keep_structure=True)
        a, b = plan_outputs([
            replace(self.left, relative_path=None), self.source("样图.png/深层/图.png"),
        ], policy, {})
        self.assertEqual(Path(a.path).name, "样图_1.png")
        self.assertEqual(Path(b.path), self.out / "样图.png/深层/图.png")
        (self.out / "样图.png").mkdir(parents=True)
        item, = plan_outputs([self.left], self.flat, {})
        self.assertEqual(Path(item.path).name, "样图_1.png")
        with self.assertRaises(ValueError):
            plan_outputs([self.left], replace(self.flat, file_overwrite=True), {})

    def test_rejects_unsafe_relative_and_rename_components(self):
        policy = replace(self.flat, keep_structure=True)
        for rel in ("../x.png", "/tmp/x.png", "C:/x.png", "D:foo/x.png", r"\\server\x.png",
                    r"..\x.png", "a/.. /x.png", "a./x.png", "dir:alias/x.png"):
            with self.subTest(relative=rel), self.assertRaises(ValueError):
                plan_outputs([replace(self.left, relative_path=rel)], policy, {})
        for prefix in ("../escape", "C:relative", "注入\\新目录", "x:stream"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                plan_outputs([self.left], policy, {"enable_rename": True, "prefix": prefix})
        self.assertFalse(self.out.exists())

    def test_rejects_redirected_subfolder_and_existing_file_as_directory(self):
        policy = replace(self.flat, keep_structure=True)
        real_resolve = Path.resolve

        def redirected(path, **kwargs):
            if path == self.out / "一":
                return self.root / "其他目录"
            return real_resolve(path, **kwargs)

        with patch.object(Path, "resolve", redirected), self.assertRaisesRegex(ValueError, "重定向"):
            plan_outputs([self.left], policy, {})
        self.out.touch()
        with self.assertRaises((ValueError, OSError)):
            plan_outputs([self.left], policy, {})

    def test_checks_create_rights_without_creating_output_or_probe_files(self):
        with patch("engine.adapters.output_files._can_create", return_value=False) as check:
            with self.assertRaisesRegex(ValueError, "无写入权限"):
                plan_outputs(self.pair, self.flat, {})
            check.assert_called_once_with(self.root, subfolder=True)
            self.assertFalse(self.out.exists())
            self.out.mkdir()
            check.reset_mock()
            with self.assertRaisesRegex(ValueError, "无写入权限"):
                plan_outputs(self.pair, self.flat, {})
            check.assert_called_once_with(self.out, subfolder=False)
            self.assertFalse(list(self.out.iterdir()))

    def test_rejects_invalid_roots_sources_and_ambiguous_identity(self):
        for root in ("", "relative", str(self.out / "../other")):
            with self.subTest(root=root), self.assertRaises(ValueError):
                plan_outputs(self.pair, replace(self.flat, root_dir=root), {})
        for sources in ([], [replace(self.left, path="a.png")], [replace(self.left, path=str(self.root))],
                        [self.left, replace(self.right, entry_id=self.left.entry_id)],
                        [self.left, replace(self.left, entry_id="dup")],
                        [self.left, replace(self.right, order=1)], [replace(self.left, order=0)]):
            with self.subTest(sources=sources), self.assertRaises(ValueError):
                plan_outputs(sources, self.flat, {})
        with self.assertRaises(ValueError):
            OutputPolicy("custom", str(self.out), file_overwrite="false")
        for photo in (self.left, self.source("三/图.cr2")):
            with self.assertRaises(ValueError):
                plan_outputs([photo], self.flat, {"output_format": "../unknown"})
