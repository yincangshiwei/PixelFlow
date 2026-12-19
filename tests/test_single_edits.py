"""全尺寸编辑副本、链式预览、覆盖和续跑隔离。"""
from unittest.mock import patch

from PIL import Image

from engine.adapters.state import current_version
from test_engine_features import LocalCase


class SingleEditsTest(LocalCase):
    def setUp(self):
        super().setUp()
        self.original = self.files[0].read_bytes()
        self.source = self.reference(0)
        self.saved = self.root / "另存.png"

    def reference(self, i):
        return {k: self.entries[i][k] for k in ("entry_id", "source_version")}

    def edit(self):
        step = self.call("single.apply", **self.source, feature_id="transparent_image",
                         options={"canvas_w": 320, "canvas_h": 180, "enable_layout": True})
        self.assertEqual([step["width"], step["height"]], [320, 180])
        return dict(self.source, edit_id=step["edit_id"])

    def test_edit_chain_and_preview_use_the_last_applied_pixels(self):
        first = self.edit()
        result = self.call("single.apply", **first, feature_id="basic_process",
                           options={"enable_dpi": True, "dpi": 400})
        edit = dict(self.source, edit_id=result["edit_id"])
        for item, width in ((edit, 320), (first, 320), (self.source, 200)):
            preview = self.call("preview.request", **item, purpose="source", revision=1,
                                feature_id="basic_process", schema_version=1, options={}, viewport={"max_size": 512})
            self.assertEqual(preview["width"], width)
        res = self.call("single.save", **edit, target=str(self.saved))
        self.assertFalse(res["overwritten"])
        with Image.open(self.saved) as image:
            self.assertEqual(image.size, (320, 180))
            self.assertEqual(round(image.info["dpi"][0]), 400)
        self.assertEqual(self.files[0].read_bytes(), self.original)
        self.assertFalse(self.call("session.list")["sessions"])

    def test_overwrite_needs_exact_version_and_rebases_the_material(self):
        edit = self.edit()
        path = self.files[0]
        self.call("single.save", **edit, target=str(path), error=True)
        self.assertEqual(path.read_bytes(), self.original)
        res = self.call("single.save", **edit, target=str(path), target_version=self.source["source_version"])
        self.assertTrue(res["overwritten"])
        self.assertTrue(self.call("single.info", entry_id=self.ids[0], source_version=res["version"])["allow_overwrite"])
        self.call("single.info", **edit, error=True)
        with Image.open(path) as image:
            self.assertEqual(image.size, (320, 180))

    def test_do_not_write_other_imports_or_stale_destinations(self):
        edit = self.edit()
        other = self.files[1]
        before = other.read_bytes()
        self.call("single.save", **edit, target=str(other), target_version=current_version(other), error=True)
        self.assertEqual(other.read_bytes(), before)
        self.saved.write_bytes(before)
        old_version = current_version(self.saved)
        self.saved.write_bytes(b"externally replaced")
        self.call("single.save", **edit, target=str(self.saved), target_version=old_version, error=True)
        self.assertEqual(self.saved.read_bytes(), b"externally replaced")
        self.call("single.save", **edit, target=str(self.saved.with_suffix(".jpg")), error=True)

    def test_readonly_can_save_a_copy(self):
        path = self.files[0]
        original_mode = path.stat().st_mode
        self.addCleanup(path.chmod, original_mode)
        path.chmod(0o444)
        edit = self.edit()
        self.assertFalse(self.call("single.info", **edit)["allow_overwrite"])
        self.call("single.save", **edit, target=str(path), target_version=current_version(path), error=True)
        self.call("single.save", **edit, target=str(self.saved))
        self.assertEqual(path.read_bytes(), self.original)
        self.assertTrue(self.saved.exists())

    def test_protect_pending_batch_and_temporary_source(self):
        edit = self.edit()
        path = self.files[0]
        for owner, name in ((self.engine.batches, "needs_source"), (self.engine.materials, "is_temporary")):
            with patch.object(owner, name, return_value=True):
                self.assertFalse(self.call("single.info", **edit)["allow_overwrite"])
                self.call("single.save", **edit, target=str(path), target_version=current_version(path), error=True)
        self.assertEqual(path.read_bytes(), self.original)

    def test_discard_only_owns_the_named_branch(self):
        one, two = self.edit(), self.edit()
        ids = [one["edit_id"], "../escape"]
        self.assertEqual(self.call("single.discard", **self.reference(1), edit_ids=ids)["removed"], 0)
        self.assertEqual(self.call("single.discard", **self.source, edit_ids=ids)["removed"], 1)
        self.call("single.info", **one, error=True)
        self.call("single.info", **two)
        self.assertEqual(self.files[0].read_bytes(), self.original)

    def test_edit_id_cannot_be_used_for_another_image_or_changed_file(self):
        edit = self.edit()
        self.call("single.info", **self.reference(1), edit_id=edit["edit_id"], error=True)
        self.call("single.info", **self.source, edit_id="../edit", error=True)
        folder = self.data / "cache" / "single" / edit["edit_id"]
        next(folder.glob("*.png")).write_bytes(b"externally replaced")
        self.call("single.save", **edit, target=str(self.saved), error=True)
        self.assertFalse(self.saved.exists())
        self.call("single.apply", **self.source, feature_id="img2doc", options={}, error=True)
        self.files[0].write_bytes(b"externally replaced")
        self.call("single.info", **self.source, error=True)
