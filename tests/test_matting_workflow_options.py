"""离线检查旧流程、预设与工作流导出。只替换模型推理，保留真实的裁边及编码。"""
import json
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from test_engine_features import LocalCase


class MattingWorkflowOptions(LocalCase):
    def setUp(self):
        super().setUp()
        example = Path(__file__).resolve().parents[1] / "docs/examples/抠图留档与并行压缩.pixelflow.json"
        self.flow = json.loads(example.read_text(encoding="utf-8-sig"))
        self.flow["nodes"] = self.flow["nodes"][:2]
        self.flow["edges"] = self.flow["edges"][:1]
        source, self.node = self.flow["nodes"]
        source["params"]["path"] = str(self.src)
        self.enterContext(patch.object(self.engine.runtime, "require_model"))
        self.enterContext(patch.object(self.engine.runtime, "snapshot", return_value={}))

    def plan_flow(self, *, error=False):
        return self.call("workflow.plan", flow=self.flow, desktop=str(self.out), concurrency=1, error=error)

    def test_old_workflow_and_presets_leave_masks_unchanged(self):
        params = self.node["params"]
        params.pop("ben3_hypothesis", None)
        params.pop("matting_protect_interior", None)
        params.pop("matting_smart", None)
        self.plan_flow()
        step = self.engine.workflows.prepared.steps[self.node["id"]]
        library = self.engine.presets
        legacy = library.validate(params, legacy=True)["options"]
        exported = library.validate(params)["options"]
        state = library._read()
        state["presets"]["旧配置"] = params
        library._write(state)
        saved = library.load("旧配置")["options"]
        self.assertNotIn("matting_smart", library._read()["presets"]["旧配置"])
        self.assertNotIn("matting_smart", params)
        for options in (step.options, legacy, exported, saved):
            self.assertEqual(options["matting_model"], "ben2")
            self.assertEqual(options["ben3_hypothesis"], "auto")
            self.assertIs(options["matting_protect_interior"], False)
            self.assertIs(options["matting_smart"], False)

    def test_new_defaults_and_explicit_choices(self):
        library = self.engine.presets
        fresh = library.load("default")["options"]
        self.assertIs(fresh["enable_matting"], False)
        self.assertIs(fresh["matting_smart"], True)
        self.assertIs(library.save("新预设", {"enable_matting": True})["options"]["matting_smart"], True)
        for smart in (False, True):
            params = dict(self.node["params"], matting_smart=smart)
            self.node["params"] = params
            self.plan_flow()
            step = self.engine.workflows.prepared.steps[self.node["id"]]
            library.save("相框", params, overwrite=True)
            for options in (step.options, library.peek("相框")["options"], library.validate(params)["options"],
                            library.validate(params, legacy=True)["options"]):
                self.assertIs(options["matting_smart"], smart)
            self.assertIs(library.load("default")["options"]["matting_smart"], True)

    def test_malformed_options_rejected_before_output(self):
        for key, value in (("ben3_hypothesis", 0), ("ben3_hypothesis", "3"),
                           ("matting_protect_interior", 1), ("matting_protect_interior", "false"),
                           ("matting_smart", 1), ("matting_smart", "false")):
            with self.subTest(key=key, value=value):
                params = dict(enable_matting=True, matting_model="ben3", **{key: value})
                self.node["params"] = params
                with self.assertRaises(ValueError):
                    self.engine.presets.validate(params)
                self.assertIn("透明图处理", self.plan_flow(error=True)["message"])
        self.assertFalse(self.out.exists())

    def test_old_session_keeps_original_mask_on_resume(self):
        from uuid import uuid4
        from engine.adapters.sessions import Sessions
        from engine.domain.batch import Session

        self.plan("transparent_image", {"enable_matting": True})
        plan = self.engine._plan
        self.assertIs(plan.options.pop("matting_smart"), True)
        job_id = uuid4().hex
        self.engine.journal.open_job(job_id, reset_current=True)
        sessions = Sessions(self.data, self.engine.journals)
        sessions.save(Session(plan, jobs=[job_id]))
        restored, = sessions.restore()
        self.assertIs(restored.plan.options["matting_smart"], False)

    def test_saved_candidate_and_protection_reach_main_image_and_copy(self):
        params = dict(self.node["params"], matting_model="ben3", ben3_hypothesis="0",
                      matting_smart=True, matting_protect_interior=True, enable_layout=True,
                      canvas_w=240, canvas_h=240)
        self.engine.presets.save("相框", params)
        self.node["params"] = self.engine.presets.load("相框")["options"]
        self.node["output"]["options"]["matting"] = True
        plan = self.plan_flow()

        def predict(image, *, model_id, hypothesis, **kwargs):
            self.assertEqual((model_id, hypothesis), ("ben3", 0))
            result = image.copy()
            result.paste((200, 80, 20, 0), (70, 25, 130, 70))
            return result

        with patch("core.processors.transparent_processor.remove_background", side_effect=predict) as infer, \
                patch("core.processors.transparent_processor.ensure_matting_session_ready", return_value={}):
            job = self.call("workflow.start", plan_id=plan["plan_id"])
            self.assertTrue(self.done.wait(15), self.events[-3:])
            self.engine.workflows.thread.join(5)
            self.assertEqual(self.events[-1]["payload"]["status"], "completed", self.events[-3:])
            self.assertEqual(infer.call_count, len(self.files))
            self.events.clear()  # 普通任务事件按 job_id 分组，工作流事件使用 run_id。
            normal, = self.success("transparent_image", dict(params, keep_matting=True), ids=self.ids[:1])
        saved = self.engine.workflows.store.plan(job["run_id"]).steps[self.node["id"]]
        self.assertEqual(saved.options["ben3_hypothesis"], "0")
        self.assertIs(saved.options["matting_smart"], True)
        self.assertIs(saved.options["matting_protect_interior"], True)
        self.assertEqual(len(plan["outputs"]), 2 * len(self.files))
        for target in saved.targets:
            for key, field, size in (("path", "path", (240, 240)), ("extra", "matting_path", (150, 80))):
                with Image.open(target[key]) as image, Image.open(normal[field]) as expected:
                    self.assertEqual(image.size, size)
                    self.assertEqual(image.getpixel((image.width // 2, image.height // 2)), (200, 80, 20, 255))
                    self.assertEqual(image.tobytes(), expected.tobytes())
