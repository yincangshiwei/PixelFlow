"""ImageSR 仅在兼容权重上加速。真实张量对照见 tools/acceptance/imagesr_steady.py。"""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.upscale import imagesr_worker as worker


class ImageSRDecodeTests(unittest.TestCase):
    def setUp(self):
        self.original = Mock(return_value="baseline")
        self.module = SimpleNamespace(_dequant_int4_grouped_to_int8=self.original)
        eager = SimpleNamespace(w4a8_int8=self.module)
        self.enterContext(patch.dict(sys.modules, {"comfy_kitchen.backends.eager": eager}))
        self.version = self.enterContext(patch("importlib.metadata.version", return_value="0.2.44"))
        self.fast = self.enterContext(patch.object(worker, "_decode_pairs", return_value="fast"))
        self.torch = SimpleNamespace(float32="float32", int8="int8", float8_e4m3fn="fp8")
        self.weight = SimpleNamespace(ndim=2, shape=(2560, 1280), dtype="int8", device="cpu",
                                      is_contiguous=lambda: True)
        self.scale = SimpleNamespace(ndim=2, shape=(2560, 160), dtype="fp8", device="cpu",
                                     is_contiguous=lambda: True)
        self.book = SimpleNamespace(shape=(16,), dtype="float32", device="cpu")

    def test_compatible_weight_and_exception_restore(self):
        with self.assertRaisesRegex(RuntimeError, "abort"), worker._w4a8_kernels(self.torch):
            result = self.module._dequant_int4_grouped_to_int8(self.weight, self.scale, self.book, 16)
            self.assertEqual(result, "fast")
            self.fast.assert_called_once_with(self.torch, self.weight, self.scale, self.book)
            raise RuntimeError("abort")
        self.assertIs(self.module._dequant_int4_grouped_to_int8, self.original)

    def test_alternative_layouts_use_baseline(self):
        with worker._w4a8_kernels(self.torch):
            decode = self.module._dequant_int4_grouped_to_int8
            self.assertEqual(decode(self.weight, self.scale, None, 16), "baseline")
            self.assertEqual(decode(self.weight, self.scale, self.book, 32), "baseline")
            self.scale.dtype = "float32"
            self.assertEqual(decode(self.weight, self.scale, self.book, 16), "baseline")
            self.scale.dtype = "fp8"
            self.scale.shape = (2560, 128)
            self.assertEqual(decode(self.weight, self.scale, self.book, 16), "baseline")
        self.fast.assert_not_called()

    def test_unknown_version_does_not_patch_or_swallow_inference_errors(self):
        self.version.return_value = "unknown"
        with self.assertRaisesRegex(AttributeError, "input"), worker._w4a8_kernels(self.torch):
            self.assertIs(self.module._dequant_int4_grouped_to_int8, self.original)
            raise AttributeError("input")

    def test_unsupported_device_uses_original_kernel_but_oom_propagates(self):
        with worker._w4a8_kernels(self.torch):
            decode = self.module._dequant_int4_grouped_to_int8
            self.fast.side_effect = RuntimeError("CUDA out of memory")
            with self.assertRaisesRegex(RuntimeError, "out of memory"):
                decode(self.weight, self.scale, self.book, 16)
            self.fast.side_effect = NotImplementedError()
            self.assertEqual(decode(self.weight, self.scale, self.book, 16), "baseline")
            self.assertEqual(decode(self.weight, self.scale, self.book, 16), "baseline")
            self.assertEqual(self.fast.call_count, 2)
