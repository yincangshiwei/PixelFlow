"""离线走 ImageSR 的引擎接口。替代设备读数和模型，真实读写输入和成片。"""
import json
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from test_engine_features import LocalCase


class ImageSrIntegration(LocalCase):
    def setUp(self):
        super().setUp()
        self.inputs = []

        def infer(_python, _weights, _identity, task, _cancelled):
            with Image.open(task["source"]) as image:
                self.inputs.append(image.size)
                size = tuple(n * task["factor"] for n in image.size)
                self.assertEqual(task["size"], size)
                image.resize(size).save(task["output"])
            return {"backend": "ImageSR", "device": "CPU"}

        runtime = self.engine.runtime
        self.enterContext(patch.object(runtime, "isolated", True))
        self.enterContext(patch.object(runtime.imagesr, "snapshot", return_value={
            "backend": "ImageSR", "device": "cpu", "cpu": True, "cuda": False, "files": {}}))
        self.available = self.enterContext(patch("engine.features.registry.available_bytes",
                                                 return_value=4 * 1024**3))
        self.worker = self.enterContext(patch("core.upscale.imagesr._infer", side_effect=infer))

    def test_square_preview_sends_full_size_to_worker_at_default_factor(self):
        path = self.src / "方图.png"
        Image.new("RGB", (3000, 3000)).save(path, compress_level=1)
        item, = self.call("import.add", paths=[str(path)])["entries"]

        # 验证实际送入模型的尺寸后取消，不分配 3600 万像素的替身输出。
        def stop(_python, _weights, _identity, task, _cancelled):
            with Image.open(task["source"]) as image:
                self.assertEqual(image.size, (3000, 3000))
            self.assertEqual(task["size"], (6000, 6000))
            raise InterruptedError("已取消预览")

        self.worker.side_effect = stop
        result = self.call("preview.request", entry_id=item["entry_id"], source_version=item["source_version"],
                           feature_id="upscale", schema_version=1, options={"engine": "imagesr"},
                           revision=1, viewport={"max_size": 512}, purpose="draft", error=True)
        self.assertEqual(result["code"], "cancelled", result)
        self.worker.assert_called_once()

    def test_webp_limit_checks_final_size_before_inference_and_keeps_valid_item(self):
        wide = self.src / "窄长图.png"
        Image.new("RGB", (8192, 16)).save(wide)
        item, = self.call("import.add", paths=[str(wide)])["entries"]
        opts = dict(engine="imagesr", output_format="webp")
        plan = self.plan("upscale", opts, ids=[item["entry_id"], self.ids[0]])
        events = self.run_plan(plan)
        failed, = [e for e in events if e["type"] == "failed"]
        self.assertIn("16383", failed["payload"]["reason"])
        self.assertFalse(Path(plan["targets"][0]["path"]).exists())
        self.assertEqual(self.inputs, [(200, 100)])
        result, = [e["payload"] for e in events if e["type"] == "succeeded"]
        self.assertEqual(result["details"]["output_size"], [400, 200])
        with Image.open(result["path"]) as saved:
            self.assertEqual(saved.format, "WEBP")
            self.assertEqual(saved.size, (400, 200))

    def test_batch_rechecks_memory_and_distinguishes_unavailable_reading_from_low_memory(self):
        self.available.side_effect = [256 * 1024**2, None]
        events = self.run_plan(self.plan("upscale", {"engine": "imagesr"}))
        self.available.assert_called_with(fallback=None)
        failed, = [e for e in events if e["type"] == "failed"]
        self.assertIn("内存", failed["payload"]["reason"])
        saved, = [e for e in events if e["type"] == "succeeded"]
        self.assertEqual(len(self.inputs), 1)
        self.assertEqual(list(self.inputs[0]), saved["payload"]["details"]["original_size"])

    def test_workflow_uses_trimmed_pixels_for_model_and_final_size(self):
        wide = self.src / "留边图.png"
        with Image.new("RGBA", (8192, 24)) as image:
            image.paste("red", (10, 2, 4010, 22))
            image.save(wide)
        item, = self.call("import.add", paths=[str(wide)])["entries"]
        path = Path(__file__).resolve().parents[1] / "docs/examples/抠图与排版.pixelflow.json"
        flow = json.loads(path.read_text(encoding="utf-8-sig"))
        _, trim, step, destination, _ = flow["nodes"]
        trim["params"].update(enable_matting=False, enable_trim=True)
        step.update(kind="upscale", params=dict(engine="imagesr", output_format="webp"))
        destination["params"]["path"] = str(self.out)
        plan = self.call("workflow.plan", flow=flow, entry_ids=[item["entry_id"]], desktop=str(self.out),
                         concurrency=1)
        self.call("workflow.start", plan_id=plan["plan_id"])
        self.assertTrue(self.done.wait(15), self.events[-3:])
        self.assertEqual(self.events[-1]["payload"]["status"], "completed", self.events[-3:])
        # 原图直接 2× 会超过 WebP 限制。裁边后可导出，长边仍超过 DLSS 上限。
        self.assertEqual(self.inputs, [(4000, 20)])
        output, = plan["outputs"]
        with Image.open(output) as saved:
            self.assertEqual(saved.format, "WEBP")
            self.assertEqual(saved.size, (8000, 40))
