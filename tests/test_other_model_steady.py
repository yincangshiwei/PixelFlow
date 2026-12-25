"""BEN2 的单头注意力优化和两种抠图模型的无损 PNG 传递。"""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from core.matting.workers import ben_worker, ben2_worker, rmbg2_worker


class AttentionTest(unittest.TestCase):
    def setUp(self):
        class Layer:
            num_heads = 1

            def __init__(self):
                self.register_forward_pre_hook = Mock()

            def forward(self, q, k, v, need_weights=True, average_attn_weights=True):
                return need_weights, average_attn_weights

        class Block:
            def __init__(self):
                self.attention = [Layer() for _ in range(4)]

        class Model:
            def __init__(self):
                self.dec_blk1, self.dec_blk2, self.dec_blk3, self.dec_blk4 = [Block() for _ in range(4)]

        self.model = Model()
        self.ben = SimpleNamespace(__version__="0.0.1", BEN_Base=Model, modeling_ben2=SimpleNamespace(MCRM=Block))
        self.enterContext(patch.dict(sys.modules, ben2=self.ben,
                                     torch=SimpleNamespace(nn=SimpleNamespace(MultiheadAttention=Layer))))
        self.first = self.model.dec_blk1.attention[0]
        self.last = self.model.dec_blk4.attention[-1]

    def test_only_skip_unused_second_output_mean(self):
        handles = ben2_worker._skip_unused_averages(self.model)
        self.assertEqual(len(handles), 16)
        self.assertIs(handles[-1], self.last.register_forward_pre_hook.return_value)
        hook = self.first.register_forward_pre_hook.call_args.args[0]
        args = (object(), object(), object())
        values, options = hook(self.first, args, {})
        self.assertIs(values, args)
        self.assertEqual(self.first.forward(*values, **options), (True, False))
        self.assertIsNone(hook(self.first, args, {"need_weights": False}))
        self.assertIsNone(hook(self.first, args + (None,), {}))

    def test_unexpected_layout_remains_unmodified(self):
        self.last.num_heads = 2
        self.assertFalse(ben2_worker._skip_unused_averages(self.model))
        self.last.num_heads = 1
        self.ben.__version__ = "future"
        self.assertFalse(ben2_worker._skip_unused_averages(self.model))
        self.first.register_forward_pre_hook.assert_not_called()

    def test_incompatible_hook_removes_prior_changes(self):
        self.last.register_forward_pre_hook.side_effect = TypeError("unsupported")
        self.assertFalse(ben2_worker._skip_unused_averages(self.model))
        self.first.register_forward_pre_hook.return_value.remove.assert_called_once_with()


class MaskTransportTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source, self.dest = tmp / "输入.png", tmp / "输出.png"
        self.alpha = Image.frombytes("L", (16, 16), bytes(range(256)))
        self.subject = Image.new("RGBA", self.alpha.size, (90, 52, 148, 255))
        self.subject.putalpha(self.alpha)
        self.subject.save(self.source)
        self.white = Image.new("RGB", self.alpha.size, "white")
        self.white.paste(self.subject, mask=self.subject.split()[-1])

    def check_image(self, actual, expected):
        self.assertEqual((actual.size, actual.mode), (expected.size, expected.mode))
        self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_background_and_alpha_for_supported_modes(self):
        for module in (ben_worker, rmbg2_worker):
            self.check_image(module._prepare_rgb(self.subject), self.white)
        gray = self.subject.convert("LA")
        self.check_image(rmbg2_worker._prepare_rgb(gray), rmbg2_worker._prepare_rgb(gray.convert("RGBA")))
        for result in (self.subject, gray, self.alpha):
            self.check_image(ben2_worker._extract_mask_from_rgba(result), self.alpha)

    def test_ben2_mask_and_refined_colour(self):
        model = Mock()
        model.inference.return_value = self.subject
        for refine in (False, True):
            result = ben2_worker._infer_one(model, self.source, self.dest, refine, return_mask=True)
            self.assertEqual(result["output_kind"], "rgba" if refine else "mask")
            self.check_image(model.inference.call_args.args[0], self.white)
            with Image.open(self.dest) as image:
                self.check_image(image, self.subject if refine else self.alpha)

    def test_rmbg_mask_and_colour(self):
        expected = self.white.convert("RGBA")
        expected.putalpha(self.alpha)
        for mask_only in (False, True):
            with patch.object(rmbg2_worker, "_predict_masks", return_value=[self.alpha]):
                result = rmbg2_worker._infer_one(None, "cpu", None, self.source, self.dest,
                                                False, return_mask=mask_only)
            self.assertEqual(result["output_kind"], "mask" if mask_only else "rgba")
            with Image.open(self.dest) as image:
                self.check_image(image, self.alpha if mask_only else expected)
