"""验证批处理的并行边界、目标次序和日志回放。"""
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4
import json

from engine.adapters import image_outputs
from engine.adapters.image_budget import MIB
from test_engine_features import LocalCase


class ScheduleTests(LocalCase):
    basic = {"enable_format": True, "output_format": "jpg", "enable_compress": True, "quality": 85}

    def test_parallel_encodes_commit_in_order_and_resume(self):
        first, second = Event(), Event()
        plan = self.plan("basic_process", self.basic)
        original = image_outputs.encode_image
        dest = [Path(row["path"]) for row in plan["targets"]]

        def encode(image, *args, **kwargs):
            if image.size[0] == 200:
                first.set()
                if not second.wait(5):
                    raise AssertionError("第二张没有并行编码")
                self.assertFalse(dest[1].exists())
            result = original(image, *args, **kwargs)
            if image.size[0] == 210:
                second.set()
            return result

        batch = self.engine.batches
        publish = batch._publish
        committed = []
        def after(event):
            publish(event)
            if event["type"] == "succeeded":
                committed.append([p.exists() for p in dest])
                batch.cancel(event["session_id"], event["job_id"])

        with patch("engine.application.batches.os.cpu_count", return_value=2), \
                patch("engine.adapters.resources._idle_fraction", return_value=1.), \
                patch("engine.application.image_schedule.available_bytes", return_value=1024*MIB), \
                patch.object(batch, "_publish", side_effect=after), \
                patch.object(image_outputs, "encode_image", side_effect=encode):
            result = self.run_plan(plan)
        self.assertEqual(committed, [[True, False]])
        self.assertTrue(first.is_set() and second.is_set())
        self.assertEqual([r["type"] for r in result],
                         ["started", "processing", "processing", "succeeded", "interrupted", "finished"])
        self.assertEqual(result[-1]["payload"]["status"], "cancelled")
        self.assertFalse(dest[1].exists())
        self.assertFalse(list(dest[0].parent.glob(".pixelflow-*")))
        stamp = dest[0].stat().st_mtime_ns
        self.done.clear()
        self.call("batch.resume", session_id=result[0]["session_id"], job_id=result[0]["job_id"], mode="resume")
        self.assertTrue(self.done.wait(10))
        self.assertEqual(self.events[-1]["payload"]["batch"]["success"], 2)
        self.assertEqual(stamp, dest[0].stat().st_mtime_ns)
        self.assertTrue(dest[1].is_file())

    def test_budget_and_overwrite_are_serial(self):
        for i, policy in enumerate(({"mode": "custom", "root_dir": str(self.out)}, {"mode": "overwrite"})):
            with self.subTest(policy=policy), patch("engine.application.image_schedule.available_bytes", return_value=(64 if i==0 else 1024)*MIB):
                plan = self.plan("basic_process", self.basic, policy=policy)
                events = self.run_plan(plan, confirm_overwrite=bool(i))
                self.assertEqual([e["type"] for e in events],
                                 ["started", "processing", "succeeded", "processing", "succeeded", "finished"])

    def test_first_encode_failure_does_not_block_second(self):
        original = image_outputs.encode_image
        def encode(image, *args, **kwargs):
            if image.width == 200:
                raise OSError("模拟第一张失败")
            return original(image, *args, **kwargs)
        plan = self.plan("basic_process", self.basic)
        with patch.object(image_outputs, "encode_image", side_effect=encode):
            rows = self.run_plan(plan)
        self.assertEqual([r["type"] for r in rows if r["type"] in ("failed", "succeeded")], ["failed", "succeeded"])
        self.assertTrue(Path(plan["targets"][1]["path"]).exists())

    def test_journal_continuation_and_readback(self):
        journal = self.engine.journal
        job, session = uuid4().hex, uuid4().hex
        journal.open_job(job, reset_current=True)
        for seq in range(1, 235):
            journal.append({"seq":seq, "job_id":job, "session_id":session, "type":"succeeded" if seq==200 else "processing",
                            "payload":{"file":seq}, "entry_id":str(seq)})
        journal.append({"seq":235,"job_id":job,"session_id":session,"type":"finished"})
        self.assertEqual(journal.replay(job)["events"][-1]["seq"], 100)
        self.assertEqual(journal.replay(job, 100)["events"][-1]["seq"], 200)
        self.assertEqual(journal.replay(job, 200)["events"][-1]["seq"], 235)
        self.assertEqual(journal.replay(job, 14)["events"][0]["seq"], 15)
        self.assertEqual(journal.result(session, job, "200"), {"file":200})
        with self.assertRaises(ValueError):
            journal.result(session,job,"201")
        disk = (journal.jobs / f"{job}.jsonl").read_bytes()
        self.assertEqual(disk, (journal.directory / "current.log").read_bytes())
        self.assertEqual([json.loads(row)["seq"] for row in disk.splitlines()], list(range(1,236)))
