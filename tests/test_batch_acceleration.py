"""真实批次入口核对分步调度、独立使用、提交保护和不同档位的执行边界。"""
from pathlib import Path
from threading import Barrier, Event, Lock
from unittest.mock import patch

from PIL import Image

from core.processors import transparent_processor as transparent
from engine.adapters.resources import cpu_limit, memory_budget
from engine.application.image_schedule import MattingPipeline, _limits, run_ordered
from test_engine_features import LocalCase


class BatchAcceleration(LocalCase):
    ai = dict(enable_matting=True, matting_model="ben3", enable_trim=False, enable_layout=False)
    layout = dict(enable_layout=True, canvas_w=250, canvas_h=250)

    def setUp(self):
        super().setUp()
        self.enterContext(patch("engine.adapters.resources.usable_cores", return_value=8))
        self.idle = self.enterContext(patch("engine.adapters.resources._idle_fraction", return_value=1.))
        self.enterContext(patch("engine.application.batches.os.cpu_count", return_value=8))
        self.enterContext(patch("engine.application.image_schedule.available_bytes", return_value=4*1024**3))

    def model(self):
        self.enterContext(patch.object(self.engine.runtime, "require_model"))
        self.enterContext(patch.object(self.engine.runtime, "snapshot", return_value={}))
        self.enterContext(patch.object(transparent, "ensure_matting_session_ready",
                                       return_value={"device": "cuda", "recommend_batch": 2}))

        def batch(images, *, batch_sizes, **kwargs):
            batch_sizes[:] = [len(images)] * len(images)
            return [im.copy() for im in images]

        return self.enterContext(patch.object(transparent, "remove_background_batch", side_effect=batch))

    def test_each_step_works_on_its_own(self):
        for step, options, size in (
            ("trim_transparent", dict(enable_trim=True, enable_layout=False), (150, 80)),
            ("place_subject_on_canvas", dict(self.layout, enable_trim=False), (250, 250)),
        ):
            join = Barrier(2, timeout=5)
            original = getattr(transparent, step)

            def together(*args, **kwargs):
                join.wait()
                return original(*args, **kwargs)

            with self.subTest(step=step), patch.object(transparent, step, together), \
                    patch.object(transparent, "ensure_matting_session_ready") as model:
                outputs = self.success("transparent_image", options)
                model.assert_not_called()
                self.assertEqual([(o["width"], o["height"]) for o in outputs], [size]*2)
        batch = self.model()
        outputs = self.success("transparent_image", self.ai)
        self.assertEqual([o["details"]["matting_batch"] for o in outputs], [2, 2])
        self.assertEqual(batch.call_count, 1)

    def test_standard_waits_for_whole_step_and_keeps_trimmed_copy(self):
        batch = self.model()
        both_trimmed = []
        trim = transparent.trim_transparent
        place = transparent.place_subject_on_canvas

        def crop(image, threshold):
            self.assertTrue(batch.called)
            result = trim(image, threshold)
            both_trimmed.append(image.width)
            return result

        def layout(*args, **kwargs):
            self.assertCountEqual(both_trimmed, [200, 210])
            return place(*args, **kwargs)

        with patch.object(transparent, "trim_transparent", crop), \
                patch.object(transparent, "place_subject_on_canvas", layout):
            outputs = self.success("transparent_image", dict(self.ai, **self.layout,
                                                             enable_trim=True, keep_matting=True))
        self.assertEqual(self.events[0]["payload"]["batch_acceleration"], "standard")
        for out in outputs:
            with Image.open(out["path"]) as main, Image.open(out["matting_path"]) as copy:
                self.assertEqual((main.size, copy.size), ((250, 250), (150, 80)))

    def test_pipeline_overlaps_and_refills_instead_of_dispatching_singles(self):
        self.enterContext(patch("engine.adapters.resources.usable_cores", return_value=16))
        for width in (2, 3):
            level = "high"
            groups, results = [], []
            encoding, inferring = Event(), Event()

            def predict(images, *args, **kwargs):
                groups.append(len(images))
                if len(groups) == 2:
                    inferring.set()
                    self.assertTrue(encoding.wait(3))
                return [(im, {}) for im in images]

            def save(index, image, details, gate):
                if index == 0:
                    encoding.set()
                    self.assertTrue(inferring.wait(3))
                if gate:
                    gate()
                return index

            def settle(index, start, result, error):
                if error:
                    raise error
                results.append(result)

            pipe = MattingPipeline(Lock(), lambda i: Image.new("RGBA", (20, 20)), save)
            with self.subTest(width=width), patch.object(pipe.processor, "matting_many", predict), \
                    patch.object(pipe.processor, "preferred_matting_batch_size", return_value=width):
                run_ordered(range(13), lambda i: None, None, settle, Event(), parallel=True,
                            options=self.ai, level=level, cost=lambda i, budget: 1, matting=pipe)
                self.assertEqual(groups, [width] * (13 // width) + [1])
                self.assertEqual(results, list(range(13)))

    def test_batch_failure_isolates_bad_image_without_dropping_sibling(self):
        self.model().side_effect = OSError("整批推理出错")

        def single(im, **kwargs):
            if im.width == 200:
                raise OSError("输入异常")
            return im.copy()

        with patch.object(transparent, "remove_background", single):
            result = self.run_plan(self.plan("transparent_image", self.ai))
        self.assertEqual([(e["type"], e["payload"]["order"]) for e in result
                          if e["type"] in ("succeeded", "failed")], [("failed", 1), ("succeeded", 2)])
        self.assertEqual(result[-2]["payload"]["details"]["matting_batch"], 1)
        self.assertTrue(Path(result[-2]["payload"]["path"]).exists())

    def test_cancel_preserves_first_file_and_resume_only_writes_second(self):
        batch = self.engine.batches
        publish = batch._publish
        plan = self.plan("transparent_image", dict(self.layout, enable_trim=True))

        def cancel(event):
            publish(event)
            if event["type"] == "succeeded":
                batch.cancel(event["session_id"], event["job_id"])

        with patch.object(batch, "_publish", cancel):
            events = self.run_plan(plan)
        self.assertEqual(events[-1]["payload"]["status"], "cancelled")
        first, second = [Path(row["path"]) for row in plan["targets"]]
        self.assertFalse(second.exists())
        self.assertFalse(list(self.out.rglob(".pixelflow-*")))
        stamp = first.stat().st_mtime_ns
        self.done.clear()
        self.call("batch.resume", session_id=events[0]["session_id"], job_id=events[0]["job_id"], mode="resume")
        self.assertTrue(self.done.wait(10))
        self.assertEqual(self.events[-1]["payload"]["batch"]["success"], 2)
        self.assertEqual(first.stat().st_mtime_ns, stamp)
        self.assertTrue(second.exists())

    def test_unexpected_scheduling_error_is_reported_and_resumable(self):
        plan = self.plan("transparent_image", self.layout)
        with patch("engine.application.image_schedule.image_cost", side_effect=[1, RuntimeError("调度中断")]), \
                self.assertLogs(level="ERROR"):
            events = self.run_plan(plan)
        self.assertEqual(events[-1]["payload"]["status"], "failed")
        self.assertIn("调度中断", events[-1]["payload"]["reason"])
        self.assertFalse(any(Path(row["path"]).exists() for row in plan["targets"]))
        self.done.clear()
        self.call("batch.resume", session_id=events[0]["session_id"], job_id=events[0]["job_id"], mode="resume")
        self.assertTrue(self.done.wait(10))
        self.assertEqual(self.events[-1]["payload"]["batch"]["success"], 2)

    def test_off_and_busy_cpu_are_serial(self):
        for level, idle in (("off", 1.), ("high", .02)):
            self.idle.return_value = idle
            self.call("runtime.update", patch={"batchAcceleration": level})
            events = self.run_plan(self.plan("transparent_image", dict(enable_trim=True, enable_layout=False)))
            self.assertEqual(events[0]["payload"]["batch_acceleration"], level)
            self.assertEqual([e["type"] for e in events[1:-1]], ["processing", "succeeded"]*2)

    def test_overlap_and_standard_share_the_same_ai_budget(self):
        for share in (1, 2, 3):
            self.assertEqual(_limits("transparent_image", share, True, "standard"),
                             _limits("transparent_image", share, True, "high"))
        with patch("engine.adapters.resources.usable_cores", return_value=32):
            self.assertEqual(_limits("transparent_image", 1, True, "high"), (6, 2*1024**3))
        self.assertGreater(_limits("transparent_image", 1, False, "high")[0],
                           _limits("transparent_image", 1, False, "standard")[0])

    def test_budgets_leave_headroom_and_follow_external_load(self):
        levels = ("standard", "high")
        self.assertEqual([cpu_limit(level) for level in levels], [4, 6])
        self.idle.return_value = .25
        self.assertEqual([cpu_limit(level) for level in levels], [2, 2])
        mib = 1024**2
        self.assertEqual([memory_budget(4000*mib, level)//mib for level in levels], [2000, 2600])
        self.assertEqual(memory_budget(400*mib, "high"), 1)
