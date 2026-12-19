"""文件操作只在隔离临时目录验证。回收使用预检，实际回收由桌面系统完成。"""
import errno
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from engine.adapters import source_files
from engine.interfaces.service import Engine


class SourceFileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "目录" / "相册" / "图.png"
        self.source.parent.mkdir(parents=True)
        with Image.new("RGB", (4, 3), "red") as img:
            img.save(self.source)
        self.data = self.source.read_bytes()
        self.finished = Event()
        self.engine = Engine(self.root / "data", lambda event: self.finished.set()
                             if event["params"]["type"] == "finished" else None)
        self.addCleanup(self.engine.close)
        reply = self.call("import.add", paths=[str(self.root / "目录")])
        self.entry = reply["entries"][0]
        self.token = reply["collection"]["id"]
        self.id = self.entry["entry_id"]
        self.file = {k: self.entry[k] for k in ("entry_id", "path", "source_version")}
        self.args = dict(feature_id="basic_process", schema_version=1, policy={"mode": "copy"},
                         options={}, entry_ids=[self.id])

    def call(self, method, fail=False, **params):
        reply = self.engine.handle(dict(request_id=uuid4().hex, protocol_version=1, method=method, params=params))
        key = "error" if fail else "result"
        self.assertIn(key, reply)
        return reply[key]

    def change(self, action, target, **opts):
        return self.call("file.manage", **self.file, action=action, destination=str(target), **opts)

    def test_rename_keeps_id_content_and_invalidates_old_paths(self):
        plan = self.call("output.plan", **self.args)
        renamed = self.source.with_name("样品.png")
        reply = self.change("rename", renamed)
        self.assertEqual(renamed.read_bytes(), self.data)
        self.assertFalse(self.source.exists())
        self.assertEqual(reply["relative_path"], "相册/样品.png")
        self.call("batch.start", plan_id=plan["plan_id"], fail=True)
        self.assertNotEqual(self.token, reply["collection"]["id"])
        self.assertEqual(self.call("output.plan", **self.args)["targets"][0]["source"], str(renamed))
        self.call("file.manage", **self.file, action="trash", fail=True)
        self.file.update(path=reply["path"], source_version=reply["source_version"])
        self.change("move", self.source)
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_output_override_uses_real_plan_without_renaming_the_source(self):
        plan = self.call("output.plan", **self.args, output_names={self.id: "封面"})
        self.assertEqual(Path(plan["targets"][0]["path"]).name, "封面.png")
        self.call("batch.start", plan_id=plan["plan_id"])
        self.assertTrue(self.finished.wait(8))
        with Image.open(self.source.with_name("封面.png")) as output:
            self.assertEqual(output.getpixel((0, 0))[:3], (255, 0, 0))
        self.assertEqual(self.source.read_bytes(), self.data)
        for name in ("../x", "nul", "测试.", "", ":stream", 1):
            self.call("output.plan", **self.args, output_names={self.id: name}, fail=True)
        self.call("output.plan", **self.args, output_names={"unknown": "x"}, fail=True)

    def test_failed_batch_blocks_original_changes_until_successful_retry(self):
        plan = self.call("output.plan", **self.args)
        self.assertFalse(self.engine.batches.needs_source(self.source))
        with patch.object(self.engine.batches, "_process", side_effect=OSError("模拟处理失败")):
            job = self.call("batch.start", plan_id=plan["plan_id"])
            self.assertTrue(self.finished.wait(8))
        self.assertTrue(self.engine.batches.needs_source(self.source))
        self.change("move", self.root / "未完成.png", fail=True)
        self.call("file.manage", **self.file, action="trash", fail=True)
        self.finished.clear()
        self.call("batch.resume", **job, mode="retry")
        self.assertTrue(self.finished.wait(8))
        self.assertFalse(self.engine.batches.needs_source(self.source))
        self.change("move", self.root / "已完成.png")

    def test_clipboard_caches_allow_copy_only(self):
        folder = self.engine.materials.extractor.clipboard
        folder.mkdir(exist_ok=True, parents=True)
        source = folder / "clip.png"
        source.write_bytes(self.data)
        entry = self.call("import.add", paths=[str(source)], source="paste")["entries"][0]
        self.file = {k: entry[k] for k in ("entry_id", "path", "source_version")}
        self.assertTrue(self.call("file.manage", **self.file, action="properties")["temporary"])
        self.call("file.manage", **self.file, action="trash", fail=True)
        self.change("move", self.root / "不能移动.png", fail=True)
        self.change("copy", self.root / "截图.png")
        self.assertEqual((self.root / "截图.png").read_bytes(), self.data)

    def test_readonly_copy_allowed_overwrite_and_mutation_blocked(self):
        self.source.chmod(0o444)
        self.addCleanup(self.source.chmod, 0o644)
        self.assertTrue(self.call("file.manage", **self.file, action="properties")["readonly"])
        self.call("file.manage", **self.file, action="trash", fail=True)
        self.change("rename", self.source.with_name("新.png"), fail=True)
        self.change("copy", self.root / "可写.png")
        self.call("output.plan", **{**self.args, "policy": {"mode": "overwrite"}}, fail=True)
        self.assertEqual((self.root / "可写.png").read_bytes(), self.data)

    def test_same_names_and_invalid_names_never_overwrite(self):
        other = self.root / "另一个.png"
        other.write_bytes(b"original")
        self.change("move", other, fail=True)
        self.change("copy", other, fail=True)
        self.change("rename", self.source.with_suffix(".exe"), fail=True)
        self.change("rename", other, fail=True)
        reply = self.change("copy", other, auto_number=True)
        self.assertEqual(Path(reply["path"]).read_bytes(), self.data)
        self.assertEqual(other.read_bytes(), b"original")
        self.assertEqual(self.source.read_bytes(), self.data)
        for name in ("../bad", "bad.", "aux", "con.txt"):
            self.call("file.mkdir", parent=str(self.root), name=name, fail=True)
        directory = self.call("file.mkdir", parent=str(self.root), name="新建文件夹")
        self.assertTrue(Path(directory["path"]).is_dir())

    @unittest.skipUnless(os.name == "nt", "Windows 文件共享协议")
    def test_open_file_without_delete_sharing_cannot_be_renamed_or_recycled(self):
        with self.source.open("rb"):
            reply = self.call("file.manage", **self.file, action="trash", fail=True)
            self.assertIn("占用", reply["message"])
            self.change("rename", self.source.with_name("新名.png"), fail=True)
            self.call("output.plan", **{**self.args, "policy": {"mode": "overwrite"}}, fail=True)
            self.change("copy", self.root / "副本.png")
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual((self.root / "副本.png").read_bytes(), self.data)

    def test_trash_only_validates_exact_version_and_does_not_unlink(self):
        self.call("file.manage", **self.file, action="trash")
        self.assertEqual(self.source.read_bytes(), self.data)
        self.source.write_bytes(b"new")
        self.call("file.manage", **self.file, action="trash", fail=True)
        self.change("move", self.root / "new.png", fail=True)
        self.assertEqual(self.source.read_bytes(), b"new")

    def test_disk_failure_occupied_or_pending_source_is_preserved(self):
        dest = self.root / "移动.png"
        with patch.object(self.engine.batches, "needs_source", return_value=True):
            self.change("move", dest, fail=True)
        with patch.object(source_files, "_exclusive_move", side_effect=PermissionError(errno.EBUSY, "busy")):
            self.change("move", dest, fail=True)
        with patch.object(source_files, "_exclusive_move", side_effect=PermissionError(errno.EACCES, "denied")):
            self.change("copy", dest, fail=True)
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse(dest.exists())
        self.assertFalse(list(self.root.glob(".pixelflow-*")))

    def test_cross_volume_delete_denied_leaves_verified_copy_and_original(self):
        dest = self.root / "新.png"
        real_move = source_files._exclusive_move
        real_unlink = Path.unlink

        def across(src, dst):
            if src == self.source:
                raise OSError(errno.EXDEV, "cross volume")
            real_move(src, dst)

        def deny(path, *args, **kwargs):
            if path == self.source:
                raise PermissionError(errno.EACCES, "denied")
            return real_unlink(path, *args, **kwargs)

        with patch.object(source_files, "_exclusive_move", across), patch.object(Path, "unlink", deny):
            result = self.change("move", dest)
        self.assertIn("已复制", result["warning"])
        self.assertEqual(dest.read_bytes(), self.data)
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(self.call("output.plan", **self.args)["targets"][0]["source"], str(self.source))

    def test_cross_volume_move_and_undo_restore_relative_folder(self):
        dest = self.root / "图.png"
        real_move = source_files._exclusive_move

        def across(src, dst):
            if src in (self.source, dest):
                raise OSError(errno.EXDEV, "cross volume")
            real_move(src, dst)

        with patch.object(source_files, "_exclusive_move", across):
            reply = self.change("move", dest)
            self.assertIsNone(reply["relative_path"])
            self.assertFalse(self.source.exists())
            self.file.update(path=reply["path"], source_version=reply["source_version"])
            back = self.change("move", self.source)
        self.assertEqual(back["relative_path"], self.entry["relative_path"])
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse(dest.exists())
