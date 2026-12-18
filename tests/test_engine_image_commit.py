"""逐文件受控提交，模拟计划后及编码期间的文件系统变化。"""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from engine.adapters.output_commit import commit_file
from engine.application.output_plan import OutputPolicy, OutputSource, plan_outputs


class TestCommitFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "输入.png"
        self.source.write_bytes(b"original")
        self.dest = self.root / "输出" / "输入.png"
        self.dest.parent.mkdir()

    def plan(self, *, overwrite=False):
        return plan_outputs(
            [OutputSource("e", str(self.source))],
            OutputPolicy("custom", str(self.dest.parent), auto_subfolder=False,
                         file_overwrite=overwrite),
            {"output_format": "png"},
        )[0]

    def assert_clean(self):
        self.assertEqual(list(self.root.rglob(".pixelflow-*")), [])

    def test_confirmed_replace_is_atomic(self):
        self.dest.write_bytes(b"before")
        item = self.plan(overwrite=True)

        def encode(path):
            self.assertEqual(path.parent, self.dest.parent)
            self.assertNotEqual(path, self.dest)
            path.write_bytes(b"after")
            self.assertEqual(self.dest.read_bytes(), b"before")

        with self.assertRaises(PermissionError):
            commit_file(item, encode)
        self.assertEqual(self.dest.read_bytes(), b"before")
        self.assertEqual(commit_file(item, encode, confirm_overwrite=True), str(self.dest))
        self.assertEqual(self.dest.read_bytes(), b"after")
        self.assert_clean()

    def test_concurrent_target_creation_and_modification(self):
        for existing in (False, True):
            if existing:
                self.dest.write_bytes(b"old")
            item = self.plan(overwrite=True)

            def encode(path):
                path.write_bytes(b"new")
                self.dest.write_bytes(b"external")

            with self.subTest(existing=existing), self.assertRaises(FileExistsError):
                commit_file(item, encode, confirm_overwrite=True)
            self.assertEqual(self.dest.read_bytes(), b"external")
            self.assert_clean()

    def test_changed_source_during_encoding(self):
        def encode(path):
            path.write_bytes(b"new")
            self.source.write_bytes(b"updated")

        with self.assertRaisesRegex(FileNotFoundError, "源文件"):
            commit_file(self.plan(), encode)
        self.assertFalse(self.dest.exists())
        self.assert_clean()

    def test_cancel_and_failure_discard_temp_and_allow_retry(self):
        item = self.plan()
        stopped = False

        def encode(path):
            nonlocal stopped
            path.write_bytes(b"partial")
            stopped = True

        with self.assertRaises(InterruptedError):
            commit_file(item, encode, cancelled=lambda: stopped)
        self.assertFalse(self.dest.exists())
        self.assert_clean()

        def fail(path):
            path.write_bytes(b"partial")
            raise OSError("编码失败")

        with self.assertRaisesRegex(OSError, "编码失败"):
            commit_file(item, fail)
        self.assertFalse(self.dest.exists())
        self.assert_clean()
        commit_file(item, lambda path: path.write_bytes(b"finished"))
        self.assertEqual(self.dest.read_bytes(), b"finished")
        self.assert_clean()

    def test_reject_outside_root_and_raw_targets(self):
        item = self.plan()
        for path in (self.root / "外部.png", self.dest.with_suffix(".nef")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                commit_file(replace(item, path=str(path)), lambda p: p.write_bytes(b"new"))
            self.assertFalse(path.exists())
        self.assert_clean()
