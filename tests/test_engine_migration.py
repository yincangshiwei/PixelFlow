"""旧文件始终只读，预设库的版本、冲突处理及中断恢复。"""
import json
from pathlib import Path
from unittest.mock import patch

from test_engine_features import LocalCase
from engine.adapters.migration import Migration


class MigrationTests(LocalCase):
    def legacy(self, relative, data):
        path = self.root/"old"/relative
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8-sig")
        return path

    def test_archive_and_undo(self):
        path = self.legacy("presets/transparent_image/样本.json", {"_schema_version":1,
                           "enable_layout":True,"canvas_w":900,"keep_matting":True})
        self.legacy("presets/transparent_image/坏参数.json",{"unknown_key":True})
        self.legacy("presets/transparent_image/无底色.json",{"enable_layout":False,"output_format":"jpg"})
        self.legacy("runtime/preset_state.json",{"transparent_image":"样本"})
        self.legacy("presets/old_tool/unused.json",{"not_supported":True})
        raw = path.read_bytes()
        report = self.call("migration.import",root=str(self.root/"old"))
        self.assertEqual(Path(report["backup"],"original",path.relative_to(self.root/"old")).read_bytes(),raw)
        self.assertEqual(path.read_bytes(),raw)
        rows = {r["name"]:r for r in report["entries"]}
        self.assertIn("unknown_key",rows["坏参数"]["reason"])
        self.assertIn("JPG",rows["无底色"]["reason"])
        self.assertEqual(rows["unused"]["status"],"skipped")
        lib = self.engine.presets
        self.assertEqual(lib.list()["selected"],"样本")
        self.assertEqual(lib.peek("样本")["options"]["canvas_w"],900)
        self.assertFalse(lib.peek("样本")["options"]["keep_matting"])
        self.assertEqual(self.call("migration.latest")["report"],report)
        self.call("migration.undo",migration_id=report["migration_id"])
        self.assertEqual(lib.list()["names"],["default"])

    def test_collision_and_no_rollback_over_later_changes(self):
        self.legacy("presets/basic_process/default.json",{"quality":68})
        self.legacy("presets/basic_process/测试.json",{"quality":20})
        args = {"feature_id":"basic_process","schema_version":1}
        self.call("preset.save",**args,name="测试",options={"quality":40})
        report = self.call("migration.import",root=str(self.root/"old"))
        self.assertEqual(self.call("preset.peek",**args,name="测试")["options"]["quality"],40)
        self.assertEqual(self.call("preset.peek",**args,name="旧版默认")["options"]["quality"],68)
        self.call("preset.rename",**args,name="测试",new_name="已改")
        self.call("preset.rename",**args,name="已改",new_name="旧版默认",error=True)
        self.assertEqual(self.call("preset.list",**args)["selected"],"已改")
        self.call("migration.undo",migration_id=report["migration_id"],error=True)

    def test_interrupt_during_multi_library_update(self):
        for f in ("basic_process","transparent_image"):
            self.legacy(f"presets/{f}/样本.json",{})
        with patch.object(self.engine.presets,"_write",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.engine.migration.import_legacy(str(self.root/"old"))
        restored = Migration(self.data,self.engine.libraries)
        self.assertEqual(restored.latest()["status"],"interrupted")
        self.assertEqual(self.engine.libraries["basic_process"].list()["names"],["default"])
