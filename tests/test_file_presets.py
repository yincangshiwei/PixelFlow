"""文件工具只共用预设库，不能通过预设扩大处理范围或获得文件操作权限。"""
import json
import shutil
import subprocess
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

from engine.interfaces.service import Engine
from test_engine_features import LocalCase


TOOLS = ("check", "info", "archive", "rename", "dedupe")


class FilePresetTests(LocalCase):
    def preset(self, tool, action, **params):
        result = self.call("preset." + action, feature_id=tool, schema_version=1, **params)
        if params.get("error"):
            self.assertEqual(result["code"], "invalid_request", result)
        return result

    @unittest.skipUnless(shutil.which("node"), "需要 Node 核对桌面表单默认值")
    def test_defaults_match_desktop(self):
        js = """
            import {defaults as inspect} from './desktop/renderer/fileTools/inspection.ts'
            import {defaults as organize} from './desktop/renderer/fileTools/organize.ts'
            import {defaults as dedupe} from './desktop/renderer/fileTools/dedupe.ts'
            console.log(JSON.stringify({check:inspect('check'),info:inspect('info'),
                archive:organize('archive'),rename:organize('rename'),dedupe:dedupe('dedupe')}))
        """
        forms = json.loads(subprocess.check_output(
            ["node", "--experimental-strip-types", "--input-type=module", "-e", js],
            cwd=Path(__file__).resolve().parents[1], timeout=20))
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertEqual(self.preset(tool, "list"), {"selected": "default", "names": ["default"]})
                self.assertEqual(self.preset(tool, "load", name="default")["options"], forms[tool])

    def test_separate_libraries_persist_and_roundtrip(self):
        samples = {
            "check": {"formats": ["JPEG", "PNG", "JPG", "TIF"], "min_width": 250},
            "info": {"columns": ["width", "path", "date", "name"], "basename": "详情.XLSX.xlsx"},
            "archive": {"rule": "filename", "secondary": "size", "pattern": "^[A-Z]+"},
            "rename": {"template": "{prefix}-{n}", "group": "prefix", "start": 101,
                       "prefix_separator": "--", "prefix_part": 2},
            "dedupe": {"similar": False, "threshold": 91},
        }
        saved = {}
        for tool, raw in samples.items():
            with self.subTest(tool=tool):
                options = self.preset(tool, "validate", options=raw)["options"]
                saved[tool] = options
                expected = {**self.preset(tool, "peek", name="default")["options"], **raw}
                if tool == "check":
                    expected["formats"] = ["jpg", "png", "tiff"]
                if tool == "info":
                    expected["basename"] = "详情"
                self.assertEqual(options, expected)
                self.assertEqual(self.preset(tool, "save", name="常用", options=raw)["options"], expected)
                self.preset(tool, "save", name="常用", options={}, error=True)
                self.preset(tool, "peek", name="default")
                self.assertEqual(self.preset(tool, "list")["selected"], "常用")
        reopened = Engine(self.data, self.receive)
        self.addCleanup(reopened.close)
        self.engine = reopened
        for tool, options in saved.items():
            with self.subTest(tool=tool):
                self.assertEqual(self.preset(tool, "list")["selected"], "常用")
                self.assertEqual(self.preset(tool, "rename", name="常用", new_name="新名")["selected"], "新名")
                self.preset(tool, "load", name="default")
                self.assertEqual(self.preset(tool, "peek", name="新名")["options"], options)
                self.assertEqual(self.preset(tool, "list")["selected"], "default")
                self.assertEqual(self.preset(tool, "load", name="新名")["options"], options)
                self.preset(tool, "save", name="新名", options={}, overwrite=True)
                self.assertEqual(self.preset(tool, "delete", name="新名")["selected"], "default")

    def test_rename_legacy_prefix_normalizes_on_read_without_migrating_library(self):
        old = {"template": "sku-{sku}-{n}", "group": "sku", "digits": 2}
        expected = {**self.preset("rename", "peek", name="default")["options"],
                    "template": "sku-{prefix}-{n}", "group": "prefix", "digits": 2,
                    "prefix_separator": "", "prefix_part": 1}
        path = self.data / "presets/rename/library.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema_version": 1, "feature_id": "rename", "selected": "旧规则",
                                    "presets": {"旧规则": old}}), encoding="utf-8")
        original = path.read_bytes()
        for action in ("peek", "load"):
            self.assertEqual(self.preset("rename", action, name="旧规则")["options"], expected)
        for legacy in (True, False):
            self.assertEqual(self.preset("rename", "validate", options=old, legacy=legacy)["options"], expected)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.preset("rename", "save", name="兼容导入", options=old)["options"], expected)
        records = json.loads(path.read_bytes())["presets"]
        self.assertEqual(records["旧规则"], old)
        self.assertEqual(records["兼容导入"], expected)

    def test_rename_import_does_not_touch_external_workbook(self):
        path = self.root / "尚未授权的目录" / "映射表.xlsx"
        raw = {"template": "{excel}_{n}", "excel_file": str(path), "match_column": 3, "data_column": 5}
        imported = {**raw, "_schema_version": 1}
        with patch("engine.features.organize._mapping", side_effect=AssertionError), \
                patch("engine.features.organize.current_version", side_effect=AssertionError), \
                patch("openpyxl.load_workbook", side_effect=AssertionError):
            for action, params in [
                ("validate", {"options": imported, "legacy": True}),
                ("save", {"name": "映射", "options": imported, "legacy": True}),
                ("peek", {"name": "映射"}), ("load", {"name": "映射"}),
            ]:
                values = self.preset("rename", action, **params)["options"]
                self.assertEqual({key: values[key] for key in raw}, raw)
                self.assertNotIn("_schema_version", values)
        self.assertFalse(path.parent.exists())
        self.preset("rename", "validate", options=imported, error=True)
        self.preset("rename", "validate", legacy=True, options={"_schema_version": 2}, error=True)

    def test_reject_scope_authority_and_results_on_import_save_and_load(self):
        for tool in TOOLS:
            for key in ("destination", "in_place", "scope", "policy", "overwrite", "entry_ids",
                        "all_entries", "rows", "selected", "keep", "undo_id", "plan_id", "authorization"):
                with self.subTest(tool=tool, key=key):
                    self.preset(tool, "validate", options={key: False}, legacy=True, error=True)
            self.preset(tool, "save", name="常用", options={})
            path = self.data / "presets" / tool / "library.json"
            before = path.read_bytes()
            self.preset(tool, "save", name="常用", options={"destination": str(self.out)},
                        overwrite=True, error=True)
            self.assertEqual(path.read_bytes(), before)
            state = json.loads(before)
            state["presets"]["外来"] = {"in_place": True}
            path.write_text(json.dumps(state), encoding="utf-8")
            self.preset(tool, "load", name="外来", error=True)
            self.assertEqual(self.preset(tool, "list")["selected"], "常用")

    def test_reject_invalid_rules_and_unrepresentable_values(self):
        cases = {
            "check": [{"formats": ["ppm"]}, {"formats": [None]}, {"max_width": 5, "min_width": 6}],
            "info": [{"columns": ["name", "name"]}, {"columns": ["path", "unknown"]},
                     {"columns": ["width"]}, {"basename": "../table"}],
            "archive": [{"rule": "date", "secondary": "date"}, {"pattern": 7},
                        {"rule": "filename", "pattern": "("}],
            "rename": [{"group": "missing"}, {"digits": 0}, {"template": "{bad}"},
                       {"prefix_separator": "a/b"}, {"prefix_separator": "a\nb"}, {"prefix_part": True},
                       {"prefix_separator": "x" * 33}, {"prefix_part": 0}, {"prefix_part": 256},
                       {"template": "{excel}", "excel_file": "../sheet.xlsx"}],
            "dedupe": [{"threshold": 100}, {"threshold": 90.5}, {"similar": 1}],
        }
        for tool, values in cases.items():
            for options in values:
                with self.subTest(tool=tool, options=options):
                    self.preset(tool, "save", name="无效", options=options, error=True)
            self.assertEqual(self.preset(tool, "list")["names"], ["default"])

    def test_changing_active_options_invalidates_pending_file_plan(self):
        pending = {"plan_id": "pending"}
        self.engine.files._plan = pending
        self.preset("check", "peek", name="default")
        self.preset("check", "validate", options={})
        self.preset("check", "load", name="missing", error=True)
        with patch.object(self.engine.files, "_future", Future()):
            self.preset("check", "load", name="default", error=True)
        self.assertIs(self.engine.files._plan, pending)
        for action, params in [
            ("save", {"name": "新参数", "options": {"max_width": 200}}),
            ("load", {"name": "新参数"}), ("delete", {"name": "新参数"}),
        ]:
            with self.subTest(action=action):
                self.engine.files._plan = pending
                self.preset("check", action, **params)
                self.assertIsNone(self.engine.files._plan)
                self.assertIn("过期", self.call("files.execute", **pending, error=True)["message"])

    def test_presets_do_not_extend_processors_migration_or_directory_scope(self):
        catalog = self.call("feature.list")["features"]
        self.assertEqual(len(catalog), 6)
        self.assertTrue(set(TOOLS).isdisjoint(row["feature_id"] for row in catalog))
        self.call("job.replay", feature_id="check", job_id="missing", error=True)
        self.plan("rename", {}, error=True)
        self.call("preset.list", feature_id="check", schema_version=2, error=True)
        self.preset("../unexpected", "save", name="test", options={}, error=True)
        self.assertFalse((self.data / "unexpected").exists())
        with patch("engine.interfaces.service.resolved_path", return_value=self.out / "library.json"):
            self.preset("check", "list", error=True)
            self.preset("check", "save", name="test", options={}, error=True)
        old = self.root / "legacy" / "presets" / "check"
        old.mkdir(parents=True)
        (old / "test.json").write_text("{}", encoding="utf-8")
        report = self.call("migration.import", root=str(self.root / "legacy"))
        self.assertEqual([row["status"] for row in report["entries"]], ["skipped"])
        self.assertEqual(self.preset("check", "list")["names"], ["default"])
