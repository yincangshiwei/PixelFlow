"""工作台文件工具的协议、快照、撤销及工作流分支验收。"""
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from PIL import Image
from openpyxl import load_workbook

from core.metadata_utils import read_image_metadata
from engine.adapters.state import current_version
from engine.domain.workflow import DEFAULTS
from engine.features import inspection, organize
from engine.interfaces.service import Engine
from test_engine_features import LocalCase
from tools.acceptance.dng_fixture import make_dng


def node(name, kind, **params):
    return dict(id=name, kind=kind, preset="", x=0, y=0, params=params,
                output=dict(enabled=kind != "source", name=name, path="", options=DEFAULTS.copy()))


def chain(*steps):
    return {"name": "整理", "version": 2, "nodes": list(steps), "edges": [
        {"from": left["id"], "to": right["id"], "port": "result", "input": "images"}
        for left, right in zip(steps, steps[1:])]}


class FileJobs(LocalCase):
    def finish(self, job):
        deadline = monotonic() + 10
        while monotonic() < deadline:
            result = self.call("files.status", **job)
            if not result["running"]:
                return result
            sleep(.005)
        self.fail("文件任务未结束")

    def analyze(self, tool, **options):
        return self.finish(self.call("files.analyze", tool=tool, entry_ids=self.ids, options=options))

    def test_bad_and_missing_are_rows_and_only_selected_workbook_writes_once(self):
        self.files[1].unlink()
        results = self.analyze("check", min_width=205)
        self.assertTrue(results["rows"][0]["issues"])
        self.assertTrue(results["rows"][1]["error"])
        self.assertTrue(self.analyze("dedupe")["rows"][1]["error"])
        options = dict(destination=str(self.root), columns=["path", "title", "width"])
        info = self.finish(self.call("files.analyze", tool="info", entry_ids=self.ids[:1], options=options))
        key = info["plan_id"]
        self.call("files.execute", plan_id=key, rows=[], error=True)
        result = self.finish(self.call("files.execute", plan_id=key))
        self.assertEqual(result["output"], info["rows"][0]["report_path"])
        self.call("files.execute", plan_id=key, error=True)
        with Path(result["output"]).open("rb") as stream:
            book = load_workbook(stream)
            self.assertEqual(list(book.active.values)[1:], [(str(self.files[0]), "旧标题", 200)])
            book.close()

    def test_shared_output_policy_controls_report_and_both_copy_tools(self):
        self.out.mkdir()
        policy = dict(mode="custom", root_dir=str(self.out), auto_subfolder=True, keep_structure=True)
        for tool, settings in (("info", {"basename": "属性"}), ("archive", {"rule": "format"}),
                               ("rename", {"template": "新图{n}"})):
            job = self.call("files.analyze", tool=tool, options=settings, policy=policy, entry_ids=self.ids)
            preview = self.finish(job)
            paths = ([preview["rows"][0]["report_path"]] if tool == "info" else
                     [r["path"] for r in preview["rows"]])
            for path in paths:
                self.assertTrue(Path(path).is_relative_to(self.out / "PixelFlow_output"))
                self.assertFalse(Path(path).exists())
            self.finish(self.call("files.execute", plan_id=preview["plan_id"]))
            self.assertTrue(all(Path(path).is_file() for path in paths))
            if tool != "info":
                self.assertEqual([Path(path).read_bytes() for path in paths], [p.read_bytes() for p in self.files])

    def test_output_policy_disallows_conflicting_or_destructive_settings(self):
        for tool, settings, policy in (
                ("info", {}, {"mode": "copy"}),
                ("rename", {"in_place": True}, {"mode": "copy"}),
                ("rename", {}, {"mode": "overwrite"}),
                ("archive", {}, {"mode": "custom", "root_dir": str(self.out), "file_overwrite": True}),
                ("check", {}, {"mode": "desktop", "root_dir": str(self.out)}),
                ("info", {"destination": str(self.out)}, {"mode": "custom", "root_dir": str(self.src)})):
            job = self.call("files.analyze", tool=tool, options=settings, policy=policy, entry_ids=self.ids)
            self.engine.files._future.exception(timeout=5)
            self.call("files.status", **job, error=True)
            self.assertFalse(self.out.exists())

    def test_snapshot_and_mutation_expire_plans(self):
        self.call("files.analyze", tool="check", options={}, error=True)
        self.call("files.analyze", tool="rename", options={}, entry_ids=self.ids,
                  all_entries=self.engine.materials.collection_id, error=True)
        for mutation in ("import.refresh", "import.remove"):
            plan = self.finish(self.call("files.analyze", tool="archive", all_entries=self.engine.materials.collection_id,
                                         options=dict(destination=str(self.out))))
            self.call(mutation, entry_ids=self.ids[:1])
            self.call("files.execute", plan_id=plan["plan_id"], error=True)
            self.assertFalse(self.out.exists())

    def test_partial_undo_preserves_conflict_and_can_retry(self):
        data = [f.read_bytes() for f in self.files]
        plan = self.analyze("rename", template="商品{n}", in_place=True)
        self.call("file.manage", action="properties", path=str(self.files[0]), entry_id=self.ids[0],
                  source_version=self.entries[0]["source_version"])
        result = self.finish(self.call("files.execute", plan_id=plan["plan_id"]))
        self.assertTrue(all(r["change"] for r in result["rows"]))
        self.files[0].write_bytes(b"other owner")
        partial = self.finish(self.call("files.undo", undo_id=result["undo_id"]))
        self.assertTrue(partial["rows"][0]["error"])
        self.assertEqual(self.files[0].read_bytes(), b"other owner")
        self.assertEqual(self.files[1].read_bytes(), data[1])
        self.files[0].unlink()
        self.call("files.undo", undo_id=result["undo_id"], error=True)
        complete = self.finish(self.call("files.undo", undo_id=partial["undo_id"]))
        self.assertNotIn("undo_id", complete)
        self.assertEqual([f.read_bytes() for f in self.files], data)
        self.assertEqual([s.path for s in self.engine.materials.select(self.ids)], list(map(str, self.files)))

    def test_undo_ignores_removed_and_reimported_files(self):
        plan = self.analyze("rename", template="移出{n}", in_place=True)
        result = self.finish(self.call("files.execute", plan_id=plan["plan_id"]))
        removed = result["rows"][0]
        self.call("import.remove", entry_ids=[removed["entry_id"]])
        fresh, = self.call("import.add", paths=[removed["path"]])["entries"]
        self.assertNotEqual(fresh["entry_id"], removed["entry_id"])
        report = self.finish(self.call("files.undo", undo_id=result["undo_id"]))
        self.assertEqual([r["entry_id"] for r in report["rows"]], self.ids[1:])
        self.assertTrue(Path(removed["path"]).is_file())
        self.assertFalse(self.files[0].exists())
        self.assertTrue(self.files[1].is_file())
        self.assertNotIn("undo_id", report)

    def test_cancel_mid_rename_undo_completed_only(self):
        plan = self.analyze("rename", template="产品{n}", in_place=True)
        renamed, resume = Event(), Event()
        manage = organize.manage

        def delay(*args, **kwargs):
            result = manage(*args, **kwargs)
            renamed.set()
            self.assertTrue(resume.wait(5))
            return result

        with patch.object(organize, "manage", delay):
            job = self.call("files.execute", plan_id=plan["plan_id"])
            try:
                self.assertTrue(renamed.wait(5))
                self.call("import.clear", error=True)
                self.call("files.analyze", tool="check", entry_ids=self.ids, options={}, error=True)
                self.assertFalse(self.call("files.cancel", job_id="other")["cancelling"])
                self.assertTrue(self.call("files.cancel", **job)["cancelling"])
            finally:
                resume.set()
            result = self.finish(job)
        self.assertTrue(result["cancelled"])
        self.assertTrue(result["rows"][1]["cancelled"])
        self.assertTrue(self.files[1].exists())
        restored = self.finish(self.call("files.undo", undo_id=result["undo_id"]))
        self.assertEqual(len(restored["rows"]), 1)
        self.assertTrue(all(f.exists() for f in self.files))

    def test_cancel_between_result_pages_invalidates_plan(self):
        rows = [{"entry_id": str(i)} for i in range(530)]
        with patch.object(inspection, "analyze", return_value=rows):
            job = self.call("files.analyze", tool="info", entry_ids=self.ids, options={})
            first = self.finish(job)
            self.assertEqual(first["next_offset"], 512)
            self.assertTrue(self.call("files.cancel", **job)["cancelling"])
            self.assertTrue(self.call("files.status", **job, offset=512)["cancelled"])
            self.call("files.execute", plan_id=first["plan_id"], error=True)

    def test_paging_and_stale_job(self):
        with patch.object(inspection, "analyze", return_value=[{"entry_id": str(i)} for i in range(530)]):
            job = self.call("files.analyze", tool="check", entry_ids=self.ids, options={})
            first = self.finish(job)
            self.assertEqual(first["next_offset"], 512)
            last = self.call("files.status", **job, offset=first["next_offset"])
            self.assertEqual(len(last["rows"]), 18)
            self.assertNotIn("next_offset", last)
        self.analyze("check")
        self.call("files.status", **job, error=True)


class RenameWorkflow(LocalCase):
    def prepare(self, flow, error=False):
        return self.call("workflow.plan", flow=flow, entry_ids=self.ids, desktop=str(self.out),
                         concurrency=2, error=error)

    def run_flow(self, flow):
        plan = self.prepare(flow)
        self.call("workflow.start", plan_id=plan["plan_id"])
        self.assertTrue(self.done.wait(15))
        self.engine.workflows.thread.join(5)
        self.assertEqual(self.events[-1]["payload"]["status"], "completed", self.events[-6:])
        return [Path(p) for p in plan["outputs"]]

    def test_legacy_prefix_and_custom_segment_in_workflows(self):
        photos = []
        for index, stem in enumerate(("甲--海边--1", "乙--海边--2", "甲--山谷--3")):
            source = self.src / (stem + ".png")
            Image.new("RGB", (30 + index, 20), "blue").save(source)
            photos.append(source)
        self.ids = [r["entry_id"] for r in self.call("import.add", paths=list(map(str, photos)))["entries"]]
        for params, expected in (
            (dict(template="{sku}_{n}", group="sku"), ["甲_001", "乙_001", "甲_002"]),
            (dict(template="{prefix}_{n}", group="prefix", prefix_separator="--", prefix_part=2),
             ["海边_001", "海边_002", "山谷_001"]),
        ):
            self.done.clear()
            copies = self.run_flow(chain(node("src", "source", selected=False), node("r", "rename", **params)))
            self.assertEqual([p.stem for p in copies], expected)
            self.assertEqual([p.read_bytes() for p in copies], [p.read_bytes() for p in photos])

    def test_parallel_outputs_match_original_filename_on_both_ports(self):
        table = self.workbook([("花 1", "产品甲"), ("花 2", "产品乙")])
        options = {"author": dict(enabled=True, source="excel", excel_file=table, data_column=2)}
        flow = chain(node("src", "source", selected=False),
                     node("names", "rename", template="{excel}", excel_file=table),
                     node("one", "metadata_edit", fields=options))
        flow["nodes"].append(node("two", "metadata_edit", fields=options))
        flow["edges"].append({"from": "names", "port": "saved", "to": "two", "input": "images"})
        files = self.run_flow(flow)
        self.assertEqual([p.name for p in files[:2]], ["产品甲.png", "产品乙.png"])
        self.assertEqual([p.read_bytes() for p in files[:2]], [p.read_bytes() for p in self.files])
        for path, expected in zip(files[2:], ["产品甲", "产品乙"] * 2, strict=True):
            self.assertEqual(read_image_metadata(path)["author"], expected)

    def test_preserve_encoded_bytes_after_conversion_and_before_renaming_again(self):
        flow = chain(node("src", "source", selected=False),
                     node("jpeg", "basic_process", enable_format=True, output_format="jpg"),
                     node("rename", "rename", template="新{n}"),
                     node("again", "rename", template="再改{original}"))
        flow["edges"][1]["port"] = "saved"
        files = self.run_flow(flow)
        for i in range(2):
            self.assertEqual(files[i].read_bytes(), files[i+2].read_bytes())
            self.assertEqual(files[i].read_bytes(), files[i+4].read_bytes())
            self.assertEqual(files[i+4].name, f"再改花 {i+1}.jpg")
            with Image.open(files[i+4]) as im:
                self.assertEqual(im.format, "JPEG")

    def test_copy_raw_and_other_non_writable_formats_never_overwrite_with_png(self):
        raw = self.src / "相机.DNG"
        make_dng(raw)
        other = self.src / "原图.jfif"
        Image.new("RGB", (30, 20)).save(other, "JPEG")
        ids = []
        for source in (raw, other):
            entry, = self.call("import.add", paths=[str(source)])["entries"]
            ids.append(entry["entry_id"])
            self.ids = ids[-1:]
            flow = chain(node("src", "source", selected=False), node("r", "rename"),
                         node("write", "basic_process", enable_format=True, output_format="png"))
            flow["nodes"][-1]["output"]["options"]["routing"] = "replace"
            self.assertIn("同格式", self.prepare(flow, error=True)["message"])
        self.ids = ids
        copies = self.run_flow(chain(node("src", "source", selected=False), node("r", "rename")))
        for source, copy in zip((raw, other), copies, strict=True):
            self.assertEqual(copy.suffix, source.suffix)
            self.assertEqual(copy.read_bytes(), source.read_bytes())

    def test_cancel_and_resume_when_replacing_rename_result(self):
        self._resume_replacing_rename()

    def test_cancel_and_resume_with_mixed_jpeg_suffix_spelling(self):
        images = [self.src / f"portrait{i}.JPEG" for i in range(2)]
        for i, image in enumerate(images):
            Image.new("RGB", (30+i, 20)).save(image)
        self.ids = [entry["entry_id"] for entry in
                    self.call("import.add", paths=list(map(str, images)))["entries"]]
        self.assertEqual(len(self.ids), 2)
        self._resume_replacing_rename(again=True)

    def _resume_replacing_rename(self, again=False):
        flow = chain(node("src", "source", selected=False), node("r", "rename"),
                     node("edit", "basic_process", enable_dpi=True, dpi=300))
        flow["nodes"][-1]["output"]["options"]["routing"] = "replace"
        if again:
            flow["nodes"].append(node("again", "rename", template="final{n}"))
            flow["edges"].append({"from": "edit", "to": "again", "port": "result", "input": "images"})
        plan = self.prepare(flow)
        publish = self.engine.workflows.publish

        def stop(event):
            publish(event)
            if event["type"] == "committed" and event["node_id"] == "edit":
                self.call("workflow.cancel", run_id=event["run_id"], attempt=1)

        with patch.object(self.engine.workflows, "publish", stop):
            job = self.call("workflow.start", plan_id=plan["plan_id"], confirm_overwrite=True)
            self.assertTrue(self.done.wait(10))
            self.engine.workflows.thread.join(5)
            self.assertEqual(self.events[-1]["payload"]["status"], "cancelled")
        first, second, *copies = plan["outputs"]
        before = current_version(first)
        if again:
            self.engine.close()
            self.engine = Engine(self.data, self.receive)
            self.addCleanup(self.engine.close)
        self.done.clear()
        self.call("workflow.retry", **job, execution_key=plan["execution_key"], confirm_overwrite=True)
        self.assertTrue(self.done.wait(10))
        self.engine.workflows.thread.join(5)
        self.assertEqual(self.events[-1]["payload"]["status"], "completed", self.events[-5:])
        self.assertEqual(current_version(first), before)
        if again:
            self.assertEqual([Path(p).read_bytes() for p in copies],
                             [Path(p).read_bytes() for p in (first, second)])
        with Image.open(second) as im:
            self.assertAlmostEqual(im.info["dpi"][0], 300, delta=.1)

    def test_forbid_overwrite_in_place_and_changed_excel(self):
        table = self.workbook([("花 1", "甲"), ("花 2", "乙")])
        rename = node("names", "rename", template="{excel}", excel_file=table)
        flow = chain(node("src", "source", selected=False), rename)
        rename["params"]["in_place"] = True
        self.prepare(flow, error=True)
        del rename["params"]["in_place"]
        rename["output"]["options"]["mode"] = "overwrite"
        self.prepare(flow, error=True)
        rename["output"]["options"]["mode"] = "desktop"
        rename["output"]["options"]["replace"] = True
        self.prepare(flow, error=True)
        rename["output"]["options"]["replace"] = False
        plan = self.prepare(flow)
        Path(table).write_bytes(b"changed")
        self.call("workflow.start", plan_id=plan["plan_id"], error=True)
        self.assertFalse(self.out.exists())
