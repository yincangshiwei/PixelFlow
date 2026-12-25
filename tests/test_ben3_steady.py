"""用轻量替身核对 BEN3 路由、候选分支和临时图像。真实模型另做严格逐值对照。"""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, call, patch

import numpy as np
from PIL import Image

from core.matting import inference
from core.matting.workers import ben3_worker as worker, pixelflow_ben3 as steady


class SteadyTests(unittest.TestCase):
    def test_decoder_markers_match_cpu_deadline_in_forward_order(self):
        model = Mock()
        head = model.model.seg_head
        with patch.object(steady, "supported", return_value=True), patch.object(steady, "stage", return_value=None) as emit:
            steady.track_cpu_decoder(model)
            for block in (head.scratch.layer4_rn, head.scratch.refinenet2, head.scratch.refinenet1,
                          head.mask_head.output_conv1, head.mask_head.upsample_2x):
                callback, = block.register_forward_hook.call_args.args
                self.assertIsNone(callback(block, (), object()))
        self.assertEqual(emit.call_args_list, [call(step) for step in inference._BEN3_PROGRESS[1:-1]])

    def test_omit_unused_last_layer_and_keep_exact_features(self):
        layers = [Mock(side_effect=lambda hidden, **kwargs: hidden + 1) for _ in range(12)]
        encoder = SimpleNamespace(layer=layers, rope_embeddings=Mock(return_value="position"),
                                  embeddings=Mock(return_value=np.arange(9)[None, :]))
        net = SimpleNamespace(encoder=encoder, n_register_tokens=4, encoder_name="enc",
                              intermediate_layer_idx={"enc": [2, 5, 8, 11]})
        features = steady._features(net, object())
        self.assertEqual(len(features), 4)
        for (feature,), i in zip(features, [2, 5, 8, 11]):
            np.testing.assert_array_equal(feature, np.arange(5, 9)[None, :] + i)
        for layer in layers[:11]:
            self.assertEqual(layer.call_count, 1)
            self.assertEqual(layer.call_args.kwargs["position_embeddings"], "position")
        layers[-1].assert_not_called()

    def test_one_branch_and_manual_zero(self):
        head = Mock()
        head.patch_size = 16
        head.process_encoder_features.return_value = ["a", "b", "c", "d"]
        for i in range(1, 5):
            getattr(head.scratch, f"layer{i}_rn").return_value = np.zeros((1, 2, 3, 4))
        head.mask_head.upsample_2x.return_value = np.zeros((1, 1, 32, 32))
        branches = [Mock(), Mock(), Mock()]
        head.mask_head.mask_heads = branches
        head.classifier_head.return_value.argmax.return_value.item.return_value = 2
        for selected, index in ((None, 2), (0, 0), (1, 1)):
            result = steady._decode(head, [], 2, selected)
            self.assertIs(result, branches[index].return_value.sigmoid.return_value)
        head.classifier_head.assert_called_once()
        for branch in branches:
            branch.assert_called_once()
        head.mask_head.upsample_2x.return_value = np.zeros((1, 1, 32, 24))
        with self.assertRaisesRegex(ValueError, "分辨率"):
            steady._decode(head, [], 2, 1)

    def test_unsupported_versions_and_incomplete_network(self):
        model = Mock()
        for ben, tr in (("0.2", "4.57.6"), ("0.1.0", "other"), ("0.1.0", "4.57.6")):
            with patch.dict(sys.modules, ben3=SimpleNamespace(__version__=ben, BEN3=type(model)),
                            transformers=SimpleNamespace(__version__=tr)):
                self.assertFalse(steady.supported(model))

    def test_guided_uses_native_head_for_all_logits_and_scores(self):
        model = Mock(image_size=1024)
        model.model.patch_size = 16
        model._autocast_context.side_effect = nullcontext
        features = [object() for _ in range(4)]
        logits, scores = Mock(), object()
        model.model.seg_head.return_value = logits, scores
        with patch.dict(sys.modules, torch=SimpleNamespace(inference_mode=nullcontext)), \
                patch.object(steady, "_normalize") as normalized, \
                patch.object(steady, "_features", return_value=features) as encode:
            masks, rank = steady.predict_guided(model, object())
        encode.assert_called_once_with(model.model, normalized.return_value.to.return_value)
        model.model.seg_head.assert_called_once_with(features, 64, 64)
        self.assertIs(masks, logits.sigmoid.return_value)
        self.assertIs(rank, scores)

    def test_guided_auto_keeps_all_candidates_and_no_state_leaks(self):
        model = Mock()
        mask = np.full((5, 7), 120, dtype=np.uint8)
        model.predict_masks.return_value = [mask]
        with TemporaryDirectory() as tmp, patch.object(steady, "supported", return_value=True) as supported, \
                patch.object(steady, "predict_one", return_value=mask) as one, \
                patch.object(worker, "_guided_masks", return_value=[mask]) as guided:
            src, dst = Path(tmp)/"in.png", Path(tmp)/"out.png"
            Image.new("RGB", (7, 5)).save(src)
            def request(hypothesis=None, guide=None):
                worker._infer_one(model, src, dst, False, return_mask=True, hypothesis=hypothesis, guide=guide)
                with Image.open(dst) as result:
                    np.testing.assert_array_equal(np.asarray(result), mask)
            request(guide="guide.png")
            guided.assert_called_once()
            one.assert_not_called()
            request(0, "guide.png")
            request()
            self.assertEqual([call.args[2] for call in one.call_args_list], [0, None])
            supported.return_value = False
            request(1)
            model.predict_masks.assert_called_once()
            self.assertEqual(model.predict_masks.call_args.kwargs, {"hypothesis": 1})

    def test_guided_single_fast_matches_full_and_multi_image_uses_upstream(self):
        model = Mock()
        # 评分最优的 0 保留背景，引导证据应让左右两张分别改选 1、2。
        choices = np.array([[[255, 255, 255]], [[255, 100, 0]], [[0, 100, 255]]], dtype=np.uint8)
        scores = np.array([0.8, 0.6, 0.4])

        def predict(batch):
            return np.stack([choices] * len(batch)), np.stack([scores] * len(batch))

        model._rgb_arrays_to_tensor.side_effect = lambda images: images
        model.predict_hypotheses.side_effect = predict
        model._postprocess_batch_same_size.side_effect = lambda masks, size: masks
        model._postprocess_one.side_effect = lambda masks, size: masks[0]
        with TemporaryDirectory() as tmp, patch.object(steady, "supported", return_value=True) as supported, \
                patch.object(steady, "predict_guided", side_effect=lambda model, batch: predict(batch)) as fast, \
                patch.object(worker, "stage") as trace:
            folder = Path(tmp)
            src = folder / "in.png"
            Image.new("RGB", (3, 1)).save(src)
            items = []
            for i, proof in enumerate(([255, 128, 0], [0, 128, 255])):
                guide = folder / f"guide{i}.png"
                Image.fromarray(np.array([proof], dtype=np.uint8)).save(guide)
                items.append({"input": src, "output": folder / f"out{i}.png", "guide": guide})
            actual = worker._predict(model, items[:1], True)
            fast.assert_called_once()
            model.predict_hypotheses.assert_not_called()
            self.assertEqual(trace.call_args_list, [
                call("ben3_read"), call("ben3_guided_fast", [(3, 1)]), call("ben3_compare"), call("write_mask")])
            self.assertEqual((actual[0]["native"], actual[0]["chosen"]), (0, 1))
            with Image.open(items[0]["output"]) as image:
                np.testing.assert_array_equal(np.asarray(image), choices[1])
            batch = worker._predict(model, items, True)
            self.assertEqual([row["chosen"] for row in batch], [1, 2])
            trace.assert_any_call("ben3_guided_full", [(3, 1), (3, 1)])
            supported.return_value = False
            self.assertEqual(worker._predict(model, items[:1], True), actual)
            trace.assert_any_call("ben3_guided_full", [(3, 1)])
            fast.assert_called_once()
            self.assertEqual(model.predict_hypotheses.call_count, 2)

    def test_inverted_alpha_hidden_color_and_legacy_worker(self):
        pixels = np.arange(256, dtype=np.uint8).reshape(16, 16)
        rgba = Image.fromarray(np.stack([pixels, 255-pixels, pixels//2, pixels], axis=-1))
        for original in (rgba, rgba.convert("LA"), rgba.convert("RGB"), rgba.convert("P")):
            original.info["comment"] = "sentinel"
            before = original.tobytes()
            mask = Image.fromarray(255-pixels)
            expected = Image.merge("RGBA", (*original.convert("RGBA").split()[:3], mask))
            actual = inference._compose_with_mask(original, mask)
            self.assertEqual(actual.tobytes(), expected.tobytes())
            self.assertEqual(original.tobytes(), before)
            self.assertEqual("comment" in actual.info, original.mode == "RGB")
        for original in (rgba, rgba.convert("LA")):
            bg = Image.new("RGB", original.size, "white")
            bg.paste(original.convert("RGBA"), mask=original.split()[-1])
            self.assertEqual(inference._prepare_rgb_for_matting(original).tobytes(), bg.tobytes())
            with TemporaryDirectory() as tmp:
                path = Path(tmp)/"mask.png"
                original.save(path)
                alpha = inference._load_mask_file(path)
            self.assertEqual(alpha.tobytes(), pixels.tobytes())
