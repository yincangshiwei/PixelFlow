"""无界面验收。只使用临时素材和独立的用户目录。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from engine.adapters.transparent import run_image
from engine.interfaces.service import Engine


class EngineTests(unittest.TestCase):
    feature = {"feature_id": "transparent_image", "schema_version": 1}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.data = self.root / "用户数据"
        self.files = [self.root / part / "同名.png" for part in ("甲", "乙")]
        for i, path in enumerate(self.files):
            path.parent.mkdir()
            with Image.new("RGBA", (120, 100)) as img:
                # 复用旧版裁剪样例中的贴边断开噪点。预期主体 50 × 60。
                img.paste((200, 40 + i, 20, 255), (40, 20, 90, 80))
                img.paste((255, 255, 255, 67), (0, 0, 2, 2))
                img.save(path)
        self.events = []
        self.finished = Event()
        self.process = run_image
        self.connect()

    def connect(self):
        def publish(message):
            self.assertEqual(message["method"], "job.event")
            event = json.loads(json.dumps(message["params"]))
            self.events.append(event)
            if event["type"] == "finished":
                self.finished.set()

        self.engine = Engine(self.data, publish, lambda *a, **kw: self.process(*a, **kw))
        self.addCleanup(self.engine.close)

    def call(self, method, *, key=None, error=False, **params):
        key = key or uuid4().hex
        reply = self.engine.handle({"protocol_version": 1, "request_id": key,
                                    "method": method, "params": params})
        self.assertEqual(reply["request_id"], key)
        expected = "error" if error else "result"
        self.assertIn(expected, reply)
        return reply[expected]

    def plan(self, **kwargs):
        materials = self.call("import.add", paths=[str(p.parent) for p in self.files]
                              + [str(self.files[0])])
        self.assertEqual(len(materials["skipped"]), 1)
        self.assertEqual(len(materials["entries"]), 2)
        self.ids = [e["entry_id"] for e in materials["entries"]]
        self.options = {"enable_layout": False}
        self.policy = {"mode": "custom", "root_dir": str(self.root / "输出"), **kwargs}
        return self.call("output.plan", **self.feature, entry_ids=self.ids,
                         policy=self.policy, options=self.options)

    def wait(self, receipt):
        self.assertTrue(self.finished.wait(8), self.events)
        self.finished.clear()
        events = [e for e in self.events if e["job_id"] == receipt["job_id"]]
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        self.assertTrue(all(e["session_id"] == receipt["session_id"] for e in events))
        self.assertEqual(sum(e["type"] == "finished" for e in events), 1)
        return events

    def test_history_retains_older_sessions_and_filters_by_batch_and_text(self):
        plan = self.plan()
        first = self.call("batch.start", plan_id=plan["plan_id"])
        self.wait(first)
        second_plan = self.call("output.plan", **self.feature, entry_ids=self.ids,
                                policy=self.policy, options=self.options)
        self.process = lambda *_args, **_kw: (_ for _ in ()).throw(OSError("模拟磁盘故障"))
        second = self.call("batch.start", plan_id=second_plan["plan_id"])
        self.wait(second)
        self.engine.close()
        self.connect()
        area = "transparent_image"
        jobs = self.call("history.list",area=area)["batches"]
        self.assertEqual({j["id"] for j in jobs},{first["job_id"],second["job_id"]})
        errors = self.call("history.query",area=area,level="error",term="磁盘故障")
        self.assertEqual(len(errors["rows"]),2)
        self.assertTrue(all(e["batch"]==second["job_id"] and "同名.png" in e["detail"] for e in errors["rows"]))
        cursor = {}
        all_rows = []
        while True:
            page = self.call("history.query",area=area,batch=first["job_id"],limit=2,**cursor)
            self.assertLessEqual(len(page["rows"]),2)
            all_rows.extend(page["rows"])
            if not page["cursor"]:
                break
            cursor = {"cursor":page["cursor"]}
        self.assertEqual([row["seq"] for row in all_rows],list(range(1,7)))
        self.assertTrue(all(row["batch"]==first["job_id"] for row in all_rows))
        self.assertFalse(self.call("history.query",area="basic_process")["rows"])
        for extra in (dict(batch="../x"),dict(cursor="abc"),dict(cursor=first["job_id"]+":5"),dict(limit=2000)):
            self.call("history.query",area=area,error=True,**extra)
        self.call("history.list",area="../logs",error=True)

    def test_old_presets_match_archived_qt_processor_pixels(self):
        # 固定样本记录了 1.1.7 版应用预设后生成的图片尺寸和像素摘要。
        # 比较 PNG 解码后的 RGBA，排除编码器与 ICC 文件头差异。
        fixture = Path(__file__).parent / "fixtures" / "qt_1_1_7_transparent.json"
        with Image.new("RGBA", (120, 100), (18, 27, 39, 0)) as image:
            image.paste((122, 39, 10, 255), (40, 20, 90, 80))
            image.paste((245, 200, 180, 128), (45, 10, 50, 30))
            image.paste((255, 255, 255, 67), (0, 0, 2, 2))
            image.save(self.files[0])
        entry, = self.call("import.add", paths=[str(self.files[0])])["entries"]
        for case in json.loads(fixture.read_text(encoding="utf-8")):
            with self.subTest(name=case["name"]):
                preset = self.call("preset.save", **self.feature, name=case["name"],
                                   options=case["options"], legacy=True)
                plan = self.call("output.plan", **self.feature, entry_ids=[entry["entry_id"]],
                                 policy={"mode": "copy"}, options=preset["options"])
                events = self.wait(self.call("batch.start", plan_id=plan["plan_id"]))
                self.assertEqual(events[-1]["payload"]["status"], "completed")
                with Image.open(events[-2]["payload"]["path"]) as actual:
                    self.assertEqual(list(actual.size), case["size"])
                    pixels = actual.convert("RGBA").tobytes()
                    self.assertEqual(hashlib.sha256(pixels).hexdigest(), case["sha256_rgba"])

    def test_real_cut_and_readback_with_persistent_replay(self):
        plan = self.plan()
        self.assertFalse((self.root / "输出").exists())
        self.options.update(enable_layout=True, canvas_w=31)
        first = self.call("batch.start", plan_id=plan["plan_id"], key="幂等")
        self.assertEqual(first, self.call("batch.start", plan_id=plan["plan_id"], key="幂等"))
        self.call("batch.start", plan_id="different", key="幂等", error=True)
        events = self.wait(first)
        self.assertEqual(events[-1]["payload"]["batch"]["success"], 2)
        written = [e for e in events if e["type"] == "succeeded"]
        self.assertEqual([e["entry_id"] for e in written], self.ids)
        for i, row in enumerate(written):
            path = Path(row["payload"]["path"])
            self.assertEqual(str(path), plan["targets"][i]["path"])
            self.assertEqual(path.name, ("同名.png", "同名_1.png")[i])
            with Image.open(path) as image:
                self.assertEqual(image.size, (50, 60))
                self.assertEqual(image.getpixel((0, 0)), (200, 40 + i, 20, 255))
        self.engine.close()
        self.connect()
        after_two = self.call("job.replay", job_id=first["job_id"], after=2)
        self.assertEqual(after_two, {"events": events[2:], "more": False})
        self.call("job.replay", job_id="../other", error=True)

    def test_overwrite_requires_confirmation_and_fresh_source(self):
        plan = self.plan(mode="overwrite")
        self.assertTrue(plan["confirm_required"])
        self.call("batch.start", plan_id=plan["plan_id"], error=True)
        self.files[1].write_bytes(b"external change")
        job = self.call("batch.start", plan_id=plan["plan_id"], confirm_overwrite=True)
        events = self.wait(job)
        self.assertEqual(events[-1]["payload"]["status"], "failed")
        self.assertEqual(self.files[1].read_bytes(), b"external change")
        self.assertEqual(events[-1]["payload"]["batch"]["success"], 1)
        self.assertEqual(events[-2]["entry_id"], self.ids[1])
        self.assertNotIn("path", events[-2]["payload"])

    def test_plan_expiry_and_strict_schema(self):
        old = self.plan()
        args = dict(self.feature, policy=self.policy, options=self.options, entry_ids=self.ids)
        for invalid in ({"entry_ids": [self.ids[0]] * 2}, {"entry_ids": ["bogus"]},
                        {"policy": {"mode": "custom", "file_overwrite": "false"}},
                        {"options": {"enable_matting": True}},
                        {"options": {"output_format": "jpg", "enable_layout": False}},
                        {"feature_id": "img2doc"}, {"schema_version": 2}):
            self.call("output.plan", **{**args, **invalid}, error=True)
        self.call("batch.start", plan_id=old["plan_id"], error=True)
        new = self.call("output.plan", **args)
        self.call("import.clear")
        self.call("batch.start", plan_id=new["plan_id"], error=True)
        self.call("output.plan", **args, error=True)
        self.assertFalse((self.root / "输出").exists())

    def test_import_too_large_fails_without_consuming_entries(self):
        paths = [str(p) for p in self.files]
        with patch("engine.interfaces.protocol.MAX_BYTES", 120):
            self.call("import.add", paths=paths, error=True)
        retry = self.call("import.add", paths=paths)
        self.assertEqual(len(retry["entries"]), 2)
        self.assertFalse(retry["skipped"])

    def test_only_selected_files_cannot_overwrite_unselected_material(self):
        original = self.files[0]
        other = original.with_suffix(".jpg")
        with Image.new("RGB", (24, 24), "green") as image:
            image.save(other)
        before = other.read_bytes()
        rows = self.call("import.add", paths=[str(original), str(other)])["entries"]
        selected = [rows[0]["entry_id"]]
        args = dict(self.feature, options={"output_format": "jpg"}, entry_ids=selected)
        for policy in ({"mode":"overwrite"}, {"mode":"custom", "root_dir":str(original.parent),
                                              "auto_subfolder":False, "file_overwrite":True}):
            failure = self.call("output.plan", **args, policy=policy, error=True)
            self.assertIn("工作区中的其他原图", failure["message"])
        self.assertEqual(other.read_bytes(), before)
        copy = self.call("output.plan", **args, policy={"mode":"copy"})
        self.assertNotEqual(copy["targets"][0]["path"], str(other))
        self.call("import.remove", entry_ids=[rows[1]["entry_id"]])
        plan = self.call("output.plan", **args, policy={"mode":"overwrite"})
        self.assertTrue(plan["confirm_required"])
        self.assertEqual(plan["targets"][0]["path"], str(other))

    def test_retry_checks_newly_imported_protected_paths(self):
        original = self.files[0]
        other = original.with_suffix(".jpg")
        other.write_bytes(b"protected")
        entry, = self.call("import.add", paths=[str(original)])["entries"]
        plan = self.call("output.plan", **self.feature, policy={"mode":"overwrite"},
                         entry_ids=[entry["entry_id"]], options={"output_format":"jpg"})
        self.process = lambda *_args, **_kw: (_ for _ in ()).throw(OSError("模拟失败"))
        job = self.call("batch.start", plan_id=plan["plan_id"], confirm_overwrite=True)
        self.wait(job)
        self.call("import.add", paths=[str(other)])
        self.process = run_image
        events = self.wait(self.call("batch.resume", **job, mode="retry"))
        self.assertIn("工作区中的其他原图", events[-2]["payload"]["reason"])
        self.assertEqual(other.read_bytes(), b"protected")

    def test_external_edits_need_refresh_but_committed_overwrites_are_known(self):
        original = self.files[0]
        entry, = self.call("import.add", paths=[str(original)])["entries"]
        args = dict(self.feature, policy={"mode":"overwrite"}, entry_ids=[entry["entry_id"]],
                    options={"enable_trim":False, "enable_layout":True, "canvas_w":50, "canvas_h":50})
        with Image.new("RGBA", (42, 42), "red") as image:
            image.save(original)
        for feature in ("transparent_image", "img2doc"):
            changed = self.call("output.plan", **{**args, "feature_id":feature, "options":{}}, error=True)
            self.assertIn("请刷新", changed["message"])
        self.call("import.refresh", entry_ids=args["entry_ids"])
        plan = self.call("output.plan", **args)
        events = self.wait(self.call("batch.start", plan_id=plan["plan_id"], confirm_overwrite=True))
        self.assertEqual(events[-1]["payload"]["status"], "completed")
        self.call("output.plan", **args)
        original.write_bytes(b"changed again")
        self.assertIn("请刷新", self.call("output.plan", **args, error=True)["message"])

    def test_import_and_plan_cursors_keep_full_order_and_expire(self):
        paths = [str(p) for p in self.files]
        page = self.call("import.add", paths=paths + paths[:1], page_size=1)
        entries = page["entries"].copy()
        stale = page["cursor"]
        rest = self.call("import.page", cursor=stale)
        entries.extend(rest["entries"])
        self.call("import.page", cursor=stale, error=True)
        last = self.call("import.page", cursor=rest["cursor"])
        self.assertEqual([e["path"] for e in entries], paths)
        self.assertEqual(last["skipped"][0]["reason"], "已导入")
        self.assertNotIn("cursor", last)
        args = dict(self.feature, all_entries=page["collection"]["id"], page_size=1,
                    policy={"mode":"copy"}, options={"enable_layout":False})
        first = self.call("output.plan", **args)
        self.call("batch.start", plan_id=first["plan_id"], error=True)
        newer = self.call("output.plan", **args)
        self.call("output.page", cursor=first["cursor"], error=True)
        rest = self.call("output.page", cursor=newer["cursor"])
        self.assertEqual([t["source"] for t in newer["targets"]+rest["targets"]], paths)
        job = self.call("batch.start", plan_id=newer["plan_id"])
        self.wait(job)
        full = self.call("session.snapshot", **job)
        a = self.call("session.snapshot", **job, limit=1)
        b = self.call("session.snapshot", **job, offset=a["next_offset"], limit=1)
        self.assertEqual(full["targets"], a["targets"]+b["targets"])
        self.assertEqual(full["states"], {**a["states"], **b["states"]})
        self.assertNotIn("next_offset", b)
        for bad in (dict(limit=0), dict(limit=2049), dict(offset=2)):
            self.call("session.snapshot", **job, **bad, error=True)

    def test_paged_import_checks_bytes_before_commit(self):
        from engine.interfaces.protocol import encode

        paths = [str(p) for p in self.files]
        with patch("engine.interfaces.protocol.MAX_BYTES", 120):
            self.call("import.add", paths=paths, page_size=1, error=True)
        # 模拟两项一起传输超限，单项都可传输的情况。
        first = self.call("import.add", paths=paths, page_size=1)
        size = len(encode({"protocol_version":1, "request_id":"x"*32, "result":first}))
        self.call("import.clear")
        with patch("engine.interfaces.protocol.MAX_BYTES", size+10):
            page = self.call("import.add", paths=paths, page_size=1024)
            self.assertEqual(len(page["entries"]), 1)
            rest = self.call("import.page", cursor=page["cursor"])
            self.assertEqual(len(rest["entries"]), 1)

    def test_restore_large_snapshot_respects_real_wire_limit(self):
        from dataclasses import replace
        from engine.adapters.sessions import Sessions
        from engine.domain.batch import Session
        from engine.interfaces.protocol import encode

        self.plan()
        base = self.engine._plan
        # 只合成长路径清单，不写入或解码上千张图。单页 1024 项本身也超过 4 MiB。
        stem = ("x" * 102 + "/") * 20
        targets = tuple(replace(base.targets[0], entry_id=f"{i:032x}", order=i,
                                source=f"{stem}{i}.png", path=f"{stem}{i}_out.png")
                        for i in range(1, 1026))
        job_id = uuid4().hex
        session = Session(replace(base, targets=targets), jobs=[job_id])
        self.engine.journal.open_job(job_id, reset_current=True)
        Sessions(self.data, self.engine.journals).save(session)
        self.engine.close()
        self.connect()
        job = dict(session_id=session.session_id, job_id=job_id)

        def wire(result):
            return encode({"protocol_version":1, "request_id":"x"*32, "result":result})

        with self.assertRaisesRegex(ValueError, "协议长度"):
            wire(self.call("session.snapshot", **job))
        ids = []
        while True:
            page = self.call("session.snapshot", **job, limit=1024, offset=len(ids))
            wire(page)
            self.assertLess(len(page["targets"]), 1024)
            self.assertEqual(list(page["states"]), [r["entry_id"] for r in page["targets"]])
            ids.extend(page["states"])
            if "next_offset" not in page:
                break
            self.assertEqual(page["next_offset"], len(ids))
        self.assertEqual(ids, list(session.status))

    def test_all_entries_is_bound_to_the_ordered_import_snapshot(self):
        args = dict(self.feature, policy={"mode": "copy"}, options={"enable_layout": False})
        previous = self.call("import.add", paths=[str(self.files[1])])
        current = self.call("import.add", paths=[str(self.files[0])])
        ids = [r["entries"][0]["entry_id"] for r in (previous, current)]
        token = current["collection"]["id"]
        self.assertEqual(current["collection"]["count"], 2)
        for invalid in ({}, {"all_entries": previous["collection"]["id"]},
                        {"all_entries": token, "entry_ids": ids[:1]}):
            result = self.call("output.plan", **args, **invalid, error=True)
            self.assertEqual(result["code"], "invalid_request")
        explicit = self.call("output.plan", **args, entry_ids=ids)
        compact = self.call("output.plan", **args, all_entries=token)
        self.assertEqual(explicit["targets"], compact["targets"])
        self.assertEqual([row["entry_id"] for row in compact["targets"]], ids)
        removed = self.call("import.remove", entry_ids=ids[:1])
        self.call("batch.start", plan_id=compact["plan_id"], error=True)
        self.call("output.plan", **args, all_entries=token, error=True)
        remaining = self.call("output.plan", **args, all_entries=removed["collection"]["id"])
        self.assertEqual([row["entry_id"] for row in remaining["targets"]], ids[1:])
        self.wait(self.call("batch.start", plan_id=remaining["plan_id"]))
        self.call("import.add", paths=[str(self.files[1])])
        self.call("output.plan", **args, all_entries=token, error=True)

    def test_journal_failure_before_processing_stops_without_writes(self):
        plan = self.plan()
        with self.assertLogs(level="ERROR"), patch.object(
            self.engine.journal, "append", side_effect=OSError("日志磁盘已满")
        ):
            result = self.wait(self.call("batch.start", plan_id=plan["plan_id"]))
        self.assertEqual(result[-1]["payload"]["status"], "failed")
        error = result[-1]["payload"]["log_error"]
        self.assertIn("日志磁盘已满", error)
        self.assertIn("磁盘空间不足", error)
        self.assertIn(str(self.engine.journal.directory), error)
        self.assertFalse((self.root / "输出").exists())

    def test_permission_error_visible_in_process_and_replay_without_credentials(self):
        plan = self.plan()
        target = plan["targets"][0]["path"]
        self.process = lambda *_args, **_kw: (_ for _ in ()).throw(
            PermissionError(13, "access denied https://host.example/x?token=PRIVATE", target))
        job = self.call("batch.start", plan_id=plan["plan_id"])
        events = self.wait(job)
        failure = next(e for e in events if e["type"]=="failed")["payload"]["reason"]
        for hint in ("读写权限", "Errno 13", target):
            self.assertIn(hint, failure)
        rows = self.call("history.query", area="transparent_image", batch=job["job_id"],
                         level="error", term="读写权限")["rows"]
        self.assertTrue(rows)
        self.assertNotIn("PRIVATE", str(rows))
        self.assertNotIn("PRIVATE", (self.engine.journal.directory/"current.log").read_text(encoding="utf-8"))

    def test_replacing_an_unfinished_session_is_explicit(self):
        plan = self.plan()
        Path(plan["targets"][1]["path"]).parent.mkdir(parents=True)
        Path(plan["targets"][1]["path"]).write_bytes(b"conflict")
        original = self.call("batch.start", plan_id=plan["plan_id"])
        self.assertEqual(self.wait(original)[-1]["payload"]["round"]["failed"], 1)
        replacement = self.call("output.plan", **self.feature, entry_ids=self.ids,
                                policy=self.policy, options=self.options)
        self.call("batch.start", plan_id=replacement["plan_id"], error=True)
        current = self.call("batch.start", plan_id=replacement["plan_id"], replace_unfinished=True)
        self.assertNotEqual(current["session_id"], original["session_id"])
        self.assertEqual(self.wait(current)[-1]["payload"]["batch"]["success"], 2)
        self.call("batch.resume", mode="retry", **original, error=True)

    def test_cancel_then_resume_and_retry_keep_targets(self):
        entered, release = Event(), Event()
        orders = []

        def process(target, options, **kwargs):
            orders.append(target.order)
            if len(orders) == 2:
                entered.set()
                release.wait(5)
            if len(orders) == 3:
                raise OSError("文件占用")
            return run_image(target, options, **kwargs)

        self.process = process
        plan = self.plan()
        job = self.call("batch.start", plan_id=plan["plan_id"])
        try:
            self.assertTrue(entered.wait(5))
            self.call("batch.cancel", **job)
            self.call("batch.resume", mode="resume", error=True, **job)
        finally:
            release.set()
        self.assertEqual(self.wait(job)[-1]["payload"]["status"], "cancelled")
        self.call("batch.resume", mode="retry", error=True, **job)
        self.call("import.clear")
        self.options["enable_layout"] = True
        self.policy["root_dir"] = "other"
        second = self.call("batch.resume", mode="resume", **job)
        self.assertNotEqual(second["job_id"], job["job_id"])
        self.assertEqual(second["session_id"], job["session_id"])
        self.assertEqual(self.wait(second)[-1]["payload"]["status"], "failed")
        self.call("batch.cancel", **job, error=True)
        self.call("batch.resume", mode="resume", error=True, **second)
        third = self.call("batch.resume", mode="retry", **second)
        events = self.wait(third)
        self.assertEqual(events[-1]["payload"]["batch"]["success"], 2)
        self.assertEqual(events[-1]["payload"]["round"]["success"], 1)
        self.assertEqual(orders, [1, 2, 2, 2])
        self.assertEqual(events[-2]["payload"]["path"], plan["targets"][1]["path"])
        self.assertEqual(events[-2]["payload"]["width"], 50)
        directory = self.data / "logs" / "transparent_image"
        current = (directory / "current.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line) for line in current], self.events)

    def test_replay_pages_do_not_drop_the_last_event(self):
        journal = self.engine.journal
        job_id = uuid4().hex
        journal.open_job(job_id, reset_current=True)
        for seq in range(1, 102):
            journal.append({"job_id": job_id, "seq": seq})
        page = self.call("job.replay", job_id=job_id)
        self.assertTrue(page["more"])
        self.assertEqual(len(page["events"]), 100)
        last = self.call("job.replay", job_id=job_id, after=page["events"][-1]["seq"])
        self.assertEqual(last, {"events": [{"job_id": job_id, "seq": 101}], "more": False})

    def test_preset_roundtrip_migration_and_atomic_failure(self):
        args = dict(self.feature, name="我的预设")
        default = self.call("preset.load", **self.feature, name="default")
        self.assertTrue(default["options"]["enable_layout"])
        result = self.call("preset.save", **args, options={"enable_canvas": False}, legacy=True)
        self.assertFalse(result["options"]["enable_layout"])
        self.call("preset.save", **args, options={}, error=True)
        self.call("preset.save", **args, options={"root_dir": "D:/"}, overwrite=True, error=True)
        with patch("engine.adapters.presets.os.replace", side_effect=PermissionError()):
            self.call("preset.save", **args, options={}, overwrite=True, error=True)
        self.engine.close()
        self.connect()
        self.assertEqual(self.call("preset.list", **self.feature)["selected"], args["name"])
        self.assertEqual(self.call("preset.load", **args), result)
        self.assertEqual(self.call("preset.delete", **args)["selected"], "default")
        self.call("preset.delete", **self.feature, name="default", error=True)

    def test_preview_result_versions_overwrite_and_retained_history(self):
        entry, = self.call("import.add", paths=[str(self.files[0])])["entries"]
        key = entry["entry_id"]
        args = {**self.feature, "source_version": entry["source_version"], "entry_id": key,
                "revision": 101, "options": {"enable_layout": False},
                "viewport": {"max_size": 16}}
        source = self.call("preview.request", purpose="source", **args)
        draft = self.call("preview.request", purpose="draft", **args)
        self.assertEqual((source["width"], source["height"]), (120, 100))
        self.assertEqual((draft["width"], draft["height"], draft["revision"]), (50, 60, 101))
        self.assertEqual(draft["pixel_height"], 16)
        plan = self.call("output.plan", **self.feature, entry_ids=[key],
                         policy={"mode": "overwrite"}, options=args["options"])
        job = self.call("batch.start", plan_id=plan["plan_id"], confirm_overwrite=True)
        row = self.wait(job)[-2]["payload"]
        self.assertNotEqual(row["output_version"], row["source_version"])
        self.call("preview.request", purpose="source", **args, error=True)
        self.call("import.remove", entry_ids=[key])
        self.engine.close()
        self.connect()
        result_args = dict(job, feature_id=self.feature["feature_id"], entry_id=key,
                           viewport={"max_size": 256, "tile": {"x": 2, "y": 1, "width": 4, "height": 5}})
        result = self.call("result.open", artifact="main", output_version=row["output_version"], **result_args)
        path = self.data / "cache" / "previews" / (result["resource_id"] + ".png")
        with Image.open(path) as image:
            self.assertEqual(image.size, (4, 5))
            self.assertEqual(image.getpixel((2, 2)), (200, 40, 20, 255))
        self.call("result.open", artifact="source", output_version=row["source_version"],
                  error=True, **result_args)
        self.files[0].write_bytes(b"changed")
        self.call("result.open", artifact="main", output_version=row["output_version"],
                  error=True, **result_args)
        self.files[0].unlink()
        self.call("result.open", artifact="main", output_version=row["output_version"],
                  error=True, **result_args)

    def test_resume_after_process_restart_and_protect_unjournalled_commit(self):
        plan = self.plan()
        job = self.call("batch.start", plan_id=plan["plan_id"])
        events = self.wait(job)
        log = self.engine.journal.jobs / (job["job_id"] + ".jsonl")
        self.engine.close()
        # 模拟第二张刚刚提交，写日志时被中断，不能按目标存在就登记为成功。
        lines = log.read_bytes().splitlines(keepends=True)
        self.assertEqual(events[-2]["type"], "succeeded")
        log.write_bytes(b"".join(lines[:-2]) + b'{"seq":')
        self.connect()
        row, = self.call("session.list")["sessions"]
        self.assertTrue(row["interrupted"])
        self.assertEqual(row["uncertain"], [plan["targets"][1]["path"]])
        self.call("batch.resume", **job, mode="resume", error=True)
        self.engine.close()
        Path(plan["targets"][1]["path"]).unlink()
        self.connect()
        continued = self.wait(self.call("batch.resume", **job, mode="resume"))
        self.assertEqual([e["entry_id"] for e in continued if e["type"] == "succeeded"], self.ids[1:])
        self.assertEqual(continued[-1]["payload"]["batch"]["success"], 2)

    def test_catalog_has_no_fictional_support(self):
        features = self.call("feature.list")["features"]
        self.assertEqual(len(features), 6)
        active = {f["feature_id"] for f in features if f["available"]}
        self.assertTrue({"transparent_image", "basic_process", "metadata_edit"} <= active)
        self.assertTrue(all(f["reason"] or f["defaults"] for f in features))
        json.dumps(features)
