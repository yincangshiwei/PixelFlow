"""离线覆盖 BEN3 选项从主进程到单张、批量和回退推理的传递。"""
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from core.matting import inference
from core.matting.workers import ben2_worker, ben3_worker


class Ben3HypothesisTest(unittest.TestCase):
    def setUp(self):
        manager = self.enterContext(patch.object(inference, "get_matting_manager")).return_value
        manager.get_default_model_id.return_value = "ben3"
        manager.is_ready.return_value = True
        manager.resolve_model_dir.return_value = manager.resolve_weight_file.return_value = None
        self.enterContext(patch.dict(inference._batch_caps, clear=True))
        self.enterContext(patch.dict(inference._sessions, clear=True))
        self.enterContext(patch.dict(inference._verified_model_envs, clear=True))
        self.session = inference._PersistentMattingWorker(
            "ben3", device="cuda", weights_dir=None, weights_file=None,
        )
        self.session._proc = Mock()
        self.session._proc.poll.return_value = None
        self.get_session = self.enterContext(patch.object(
            inference, "_get_or_create_session", return_value=self.session,
        ))
        self.session._send_and_recv = Mock(side_effect=self.exchange)
        self.model = Mock()
        self.model.predict_masks.side_effect = self.predict
        self.enterContext(patch.object(ben3_worker, "_load_model", return_value=(self.model, "cpu")))
        self.images = [Image.new("RGB", (3, n), "blue") for n in (2, 4, 6)]

    @staticmethod
    def predict(images, *, hypothesis=None):
        value = 100 if hypothesis is None else 30 + hypothesis
        return [np.full((im.height, im.width), value, dtype=np.uint8) for im in images]

    def exchange(self, request, timeout):
        # 只替换子进程管道，保留前后处理、JSON 分派及 PNG 读写。
        with patch("sys.stdin", io.StringIO(json.dumps(request))), \
             patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(ben3_worker.main(["--serve"]), 0)
        ready, result = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(ready["event"], "ready")
        self.assertTrue(result["ok"], result)
        return result

    def test_selected_batch_tail_and_auto(self):
        for index in (0, 1, 2, None):
            with self.subTest(index=index):
                result = inference.remove_background_batch(self.images, batch_size=2, hypothesis=index)
                expected = 100 if index is None else 30 + index
                for image, out in zip(self.images, result, strict=True):
                    self.assertEqual(out.size, image.size)
                    self.assertEqual(out.getpixel((0, 0)), (0, 0, 255, expected))
                calls = self.model.predict_masks.call_args_list[-2:]
                self.assertEqual([len(call.args[0]) for call in calls], [2, 1])
                expected_kwargs = {} if index is None else {"hypothesis": index}
                self.assertEqual([call.kwargs for call in calls], [expected_kwargs] * 2)
        for call in self.session._send_and_recv.call_args_list[-2:]:
            self.assertNotIn("hypothesis", call.args[0])

    def test_reduced_batch_and_single_fallback_keep_zero(self):
        send = self.session._send_and_recv
        # 首次 OOM 降批，第二次按单张兜底，剩余一张继续用缩小的批次。
        failures = iter([
            inference.MattingError("oom", oom=True), inference.MattingError("invalid batch"),
        ])

        def retry(request, timeout):
            failure = next(failures, None)
            if failure:
                raise failure
            return self.exchange(request, timeout)

        send.side_effect = retry
        result = inference.remove_background_batch(self.images[:2], batch_size=2, hypothesis=0)
        self.assertEqual([im.getpixel((0, 0))[3] for im in result], [30, 30])
        requests = [call.args[0] for call in send.call_args_list]
        self.assertEqual([req["cmd"] for req in requests], ["infer_batch", "infer_batch", "infer", "infer_batch"])
        self.assertTrue(all(req["hypothesis"] == 0 for req in requests))

    def test_oneshot_fallback(self):
        def run(cmd, **kwargs):
            with patch("sys.stdout", io.StringIO()) as stdout:
                code = ben3_worker.main(cmd[2:])
            return Mock(returncode=code, stdout=stdout.getvalue(), stderr="")

        self.session._send_and_recv.side_effect = OSError("pipe closed")
        with patch.object(inference, "_ensure_model_env_ready", return_value="python"), \
             patch.object(inference.subprocess, "run", side_effect=run):
            result = inference.remove_background(self.images[0], hypothesis=1)
            self.guided_model()
            guide = self.guide()
            auto = inference.remove_background(self.images[0], guide=guide)
        self.assertEqual(result.getpixel((0, 0)), (0, 0, 255, 31))
        self.assertEqual(auto.getpixel((2, 0))[3], 0)
        self.assertEqual((guide.native, guide.chosen), (0, 1))

    @staticmethod
    def guide(reverse=False):
        row = [0, 128, 255] if reverse else [255, 128, 0]
        return inference.MattingGuide(Image.fromarray(np.array([row, row], dtype=np.uint8)))

    def guided_model(self):
        # 最高排序候选保留全部背景。另两个候选分别保留左侧、右侧。
        def forward(images):
            masks = np.full((len(images), 3, 4, 6), 255, dtype=np.uint8)
            masks[:, 1, :, 3:] = 0
            masks[:, 2, :, :3] = 0
            return masks, np.tile([0.8, 0.6, 0.4], (len(images), 1))

        def resize(mask, hw):
            return np.asarray(Image.fromarray(mask).resize(hw[::-1], Image.Resampling.NEAREST))

        self.model._rgb_arrays_to_tensor.side_effect = lambda images: images
        self.model.predict_hypotheses.side_effect = forward
        self.model._postprocess_one.side_effect = lambda masks, hw: resize(masks[0], hw)
        self.model._postprocess_batch_same_size.side_effect = lambda masks, hw: np.stack(
            [resize(mask, hw) for mask in masks]
        )

    def test_mixed_guides_choose_per_image_in_one_forward(self):
        self.guided_model()
        left, right = self.guide(), self.guide(True)
        result = inference.remove_background_batch(self.images, batch_size=3, guides=[left, None, right])
        self.assertEqual((left.native, left.chosen, right.native, right.chosen), (0, 1, 0, 2))
        self.assertEqual([im.size for im in result], [im.size for im in self.images])
        self.assertEqual([im.getpixel((0, 0))[3] for im in result], [255, 255, 0])
        self.assertEqual([im.getpixel((2, 0))[3] for im in result], [0, 255, 255])
        self.model.predict_hypotheses.assert_called_once()
        self.model.predict_masks.assert_not_called()
        items = self.session._send_and_recv.call_args.args[0]["items"]
        self.assertNotIn("guide", items[1])
        self.assertFalse(Path(items[0]["guide"]).exists())

    def test_guides_follow_split_batch_failure_and_tail(self):
        self.guided_model()
        left, right = self.guide(), self.guide(True)
        def fail_batch(request, timeout):
            if request["cmd"] == "infer_batch":
                raise inference.MattingError("batch unavailable", oom=True)
            return self.exchange(request, timeout)

        self.session._send_and_recv.side_effect = fail_batch
        inference.remove_background_batch(self.images, batch_size=2, guides=[None, left, right])
        self.assertEqual((left.chosen, right.chosen), (1, 2))
        self.assertEqual(self.model.predict_hypotheses.call_count, 2)

    def test_manual_choice_and_other_models_ignore_guide(self):
        guide = self.guide()
        result = inference.remove_background_batch(self.images, batch_size=2, hypothesis=0,
                                                   guides=[guide] * 3)
        self.assertTrue(all(im.getpixel((0, 0))[3] == 30 for im in result))
        for model in ("ben2", "rmbg2"):
            inference.remove_background(self.images[0], model_id=model, guide=guide)
        self.model.predict_hypotheses.assert_not_called()
        self.assertEqual((guide.native, guide.chosen), (None, None))
        with self.assertRaisesRegex(inference.MattingError, "引导图数量"):
            inference.remove_background_batch(self.images, guides=[guide])

    def test_weak_or_missing_evidence_retains_native_ranking(self):
        guide = np.array([[255, 128, 0]], dtype=np.uint8)
        scores = np.array([0, 0.7, 0.7])
        # 0 的前景高 6%，但先验较弱，2 的前景高 2%，差异很小。未知区不计分。
        masks = np.array([[[215, 255, 0]], [[200, 0, 0]], [[205, 255, 0]]], dtype=np.uint8)
        self.assertEqual(ben3_worker._choose_mask(masks, scores, guide, 1), 1)
        masks[0, 0, 0] = 255
        self.assertEqual(ben3_worker._choose_mask(masks, scores, guide, 1), 0)
        guide[0, 2] = 128
        self.assertEqual(ben3_worker._choose_mask(masks, scores, guide, 1), 1)

    def test_invalid_model_or_hypothesis_never_starts_inference(self):
        for model, index in [("ben2", 0), ("rmbg2", 1), ("ben3", False), ("ben3", "1"),
                             ("ben3", 1.0), ("ben3", -1), ("ben3", 3)]:
            with self.subTest(model=model, index=index):
                with self.assertRaisesRegex(inference.MattingError, "候选蒙版"):
                    inference.remove_background(self.images[0], model_id=model, hypothesis=index)
                with self.assertRaisesRegex(inference.MattingError, "候选蒙版"):
                    inference.remove_background_batch(self.images, model_id=model, hypothesis=index)
        self.get_session.assert_not_called()

    def test_ben2_shared_worker_keeps_original_call(self):
        request = {"cmd": "infer", "input": "a", "output": "b", "return_mask": True}
        stream = io.StringIO("\n".join(map(json.dumps, [request, {**request, "hypothesis": 0}])))
        with patch.object(ben2_worker, "_load_model", return_value=(self.model, "cpu")), \
             patch.object(ben2_worker, "_infer_one", return_value={"ok": True}) as infer, \
             patch("sys.stdin", stream), patch("sys.stderr", io.StringIO()), \
             patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(ben2_worker.main(["--serve"]), 0)
        _, valid, invalid = map(json.loads, output.getvalue().splitlines())
        self.assertTrue(valid["ok"])
        self.assertFalse(invalid["ok"])
        infer.assert_called_once_with(self.model, "a", "b", False, return_mask=True)

    def test_malformed_worker_request_does_not_reach_model(self):
        lines = [json.dumps({"cmd": "infer", "input": "a", "output": "b", "hypothesis": value})
                 for value in (True, -1, 3, "2", 1.0)]
        with patch("sys.stdin", io.StringIO("\n".join(lines))), \
             patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(ben3_worker.main(["--serve"]), 0)
        errors = list(map(json.loads, output.getvalue().splitlines()[1:]))
        self.assertEqual(len(errors), len(lines))
        for error in errors:
            self.assertFalse(error["ok"])
            self.assertIn("候选蒙版", error["error"])
        self.model.predict_masks.assert_not_called()
