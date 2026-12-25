"""独立 ImageSR 工作进程的设备选择、错误分类和 CPU 算子测试，无需主程序安装 torch。"""
import gc
import io
import json
import os
import sys
import tempfile
import unittest
import weakref
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from core.upscale import imagesr_worker as worker


class ImageSrWorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.weights = self.root / "W4A8.safetensors"
        self.input = self.root / "原图.png"
        self.output = self.root / "输出.png"
        Image.new("RGBA", (3, 2), "blue").save(self.input)
        self.torch = Mock()
        self.torch.inference_mode.side_effect = nullcontext
        self.torch.autocast.return_value = nullcontext()
        self.torch.ones.return_value = np.ones((4, 4))
        self.cuda = self.torch.cuda
        self.cuda.is_available.return_value = self.cuda.is_bf16_supported.return_value = True
        self.cuda.get_device_name.return_value = "Test GPU"
        self.cuda.max_memory_allocated.return_value = 3237 * 2**20
        self.cuda.mem_get_info.return_value = (6 * 2**30, 8 * 2**30)
        self.pipeline = Mock(return_value=SimpleNamespace(images=[Image.new("RGB", (6, 4))]))
        self.load = Mock(return_value=self.pipeline)
        self.quantization = Mock()
        self.registry = Mock()
        self.registry.use_backend.side_effect = lambda name: nullcontext()
        self.enterContext(patch.dict(os.environ))
        self.enterContext(patch.dict(sys.modules, {
            "torch": self.torch,
            "kandinsky_image_sr.quantization": SimpleNamespace(load_quantized_pipeline=self.load),
            "comfy_kitchen": SimpleNamespace(registry=self.registry),
            "comfy_kitchen.backends.eager": SimpleNamespace(quantization=self.quantization),
        }))

    def serve(self, *args, count=1, size=(6, 4), sizes=None):
        task = dict(source=str(self.input), output=str(self.output), factor=2, creativity=2)
        requests = io.StringIO("".join(json.dumps(dict(task, size=s)) + "\n" for s in sizes or [size] * count))
        with patch.object(sys, "argv", ["worker", str(self.weights), *args]), \
             patch.object(sys, "stdin", requests), patch.object(sys, "stdout", io.StringIO()) as replies:
            worker.run()
        return list(map(json.loads, replies.getvalue().splitlines()))

    def test_loader_skips_optional_text_import_and_restores_it_before_weights(self):
        sys.modules.pop("diffusers", None)
        sys.modules.pop("transformers", None)
        seen = []

        def get_loader(_):
            seen.append(sys.modules["transformers"])
            return self.load

        module = type("Quantization", (), {"load_quantized_pipeline": property(get_loader)})
        sys.modules["kandinsky_image_sr.quantization"] = module()
        self.assertIs(worker._pipeline_loader(), self.load)
        self.assertEqual(seen, [None])
        self.assertNotIn("transformers", sys.modules)
        existing = sys.modules["transformers"] = object()
        self.assertIs(worker._pipeline_loader(), self.load)
        self.assertIs(sys.modules["transformers"], existing)
        self.assertEqual(seen, [None, existing])

    def test_loader_retries_only_if_the_optional_dependency_is_required(self):
        sys.modules.pop("diffusers", None)
        sys.modules.pop("transformers", None)
        dependency = "transformers"
        attempts = []

        def get_loader(_):
            attempts.append("transformers" in sys.modules)
            if attempts[-1]:
                raise ModuleNotFoundError(name=dependency)
            return self.load

        module = type("Quantization", (), {"load_quantized_pipeline": property(get_loader)})
        sys.modules["kandinsky_image_sr.quantization"] = module()
        self.assertIs(worker._pipeline_loader(), self.load)
        self.assertEqual(attempts, [True, False])
        self.assertNotIn("transformers", sys.modules)
        dependency = "comfy_kitchen"
        attempts.clear()
        with self.assertRaises(ModuleNotFoundError) as error:
            worker._pipeline_loader()
        self.assertEqual(error.exception.name, dependency)
        self.assertEqual(attempts, [True])
        self.assertNotIn("transformers", sys.modules)

    def test_cpu_disables_cuda_reuses_pipeline_and_keeps_w4a8(self):
        with patch.object(os, "cpu_count", return_value=32):
            first, second = self.serve("cpu", count=2)
        self.assertEqual(first, second)
        self.assertEqual(first, dict(backend="Kandinsky ImageSR 2.0 W4A8", device="CPU", peak_vram_mib=0))
        self.assertEqual(os.environ["CUDA_VISIBLE_DEVICES"], "-1")
        self.assertEqual(self.cuda.mock_calls, [])
        self.torch.set_num_threads.assert_called_once_with(12)
        self.load.assert_called_once_with(str(self.root), self.weights, "cpu")
        self.pipeline.vae.float.assert_not_called()
        self.pipeline.vae.to.assert_called_once_with(dtype=self.torch.float32, memory_format=self.torch.channels_last)
        self.pipeline.vae.enable_tiling.assert_called_once()
        self.assertEqual(self.pipeline.vae.tile_sample_min_size, 512)
        self.assertEqual(self.pipeline.vae.tile_latent_min_size, 64)
        self.assertEqual(self.pipeline.call_count, 2)
        self.assertEqual(self.pipeline.call_args.kwargs, dict(upscale_factor=2, creativity=2, tile_batch_size=1))
        self.registry.use_backend.assert_called_with("eager")
        with Image.open(self.output) as output:
            self.assertEqual((output.size, output.mode), ((6, 4), "RGB"))

    def test_auto_prefers_working_cuda_and_preserves_statistics(self):
        first, second = self.serve("auto", count=2)
        self.assertEqual(first, second)
        self.assertEqual(first["device"], "Test GPU")
        self.assertEqual(first["peak_vram_mib"], 3237)
        self.cuda.is_bf16_supported.assert_called_once_with(including_emulation=False)
        self.torch.ones.assert_called_once_with((4, 4), device="cuda", dtype=self.torch.bfloat16)
        self.load.assert_called_once_with(str(self.root), self.weights, "cuda")
        self.assertEqual(self.cuda.reset_peak_memory_stats.call_count, 2)
        self.registry.use_backend.assert_not_called()
        self.pipeline.vae.float.assert_not_called()
        self.pipeline.vae.to.assert_not_called()

    def test_previous_full_resolution_output_is_released_before_next_request(self):
        outputs = []

        def render(*args, **kwargs):
            gc.collect()
            if outputs:
                self.assertIsNone(outputs[-1]())
            image = Image.new("RGB", (6, 4))
            outputs.append(weakref.ref(image))
            return SimpleNamespace(images=[image])

        self.pipeline.side_effect = render
        first, second = self.serve("auto", count=2)
        self.assertEqual(first, second)
        self.assertEqual(len(outputs), 2)

    def test_auto_uses_cpu_if_cuda_is_missing_or_bf16_operation_fails(self):
        self.cuda.is_available.return_value = False
        self.assertEqual(self.serve("auto")[0]["device"], "CPU")
        self.cuda.is_available.return_value = True
        self.cuda.is_bf16_supported.return_value = False
        self.assertEqual(self.serve("auto")[0]["device"], "CPU")
        self.cuda.is_bf16_supported.return_value = True
        self.torch.ones.return_value = np.zeros((4, 4))
        self.assertEqual(self.serve("auto")[0]["device"], "CPU")
        self.torch.ones.side_effect = RuntimeError("CUDA driver error")
        self.assertEqual(self.serve("auto")[0]["device"], "CPU")
        self.cuda.reset_peak_memory_stats.assert_not_called()
        self.assertEqual([call.args[-1] for call in self.load.call_args_list], ["cpu"] * 4)

    def test_explicit_cuda_and_legacy_invocation_fail_if_cuda_is_missing(self):
        self.cuda.is_available.return_value = False
        for args in ((), ("cuda",)):
            with self.subTest(args=args):
                result, = self.serve(*args)
                self.assertIn("CUDA", result["error"])
                self.assertNotIn("fallback_cpu", result)
        self.assertIn("设备", self.serve("wrong")[0]["error"])
        self.load.assert_not_called()

    def test_probe_oom_tries_offload_once_before_cpu(self):
        self.torch.ones.side_effect = RuntimeError("CUDA out of memory")
        for mode in ("auto", "cuda"):
            with self.subTest(mode=mode):
                result, = self.serve(mode)
                self.assertTrue(result["oom"])
                self.assertNotIn("fallback_cpu", result)
        result, = self.serve("offload")
        self.assertNotIn("oom", result)
        self.assertTrue(result["fallback_cpu"])
        self.load.assert_not_called()

    def test_only_auto_retries_gpu_failures_in_load_or_inference(self):
        self.load.side_effect = RuntimeError("CUDA out of memory")
        result, = self.serve("auto", count=2)
        self.assertTrue(result["oom"])
        self.assertTrue(result["fallback_cpu"])
        result, = self.serve("cuda")
        self.assertTrue(result["oom"])
        self.assertNotIn("fallback_cpu", result)
        self.load.side_effect = None
        self.pipeline.side_effect = RuntimeError("CUDA error: no kernel image is available")
        self.assertTrue(self.serve("auto")[0]["fallback_cpu"])
        for device in ("cuda", "cpu"):
            self.assertNotIn("fallback_cpu", self.serve(device)[0])
        for error in (ValueError("Invalid ConvRot weight"), RuntimeError("corrupt model"), OSError("disk full")):
            self.pipeline.side_effect = error
            result, = self.serve("auto")
            self.assertIn(str(error), result["error"])
            self.assertNotIn("fallback_cpu", result)

    def test_low_free_memory_uses_cpu_weights_but_cuda_compute(self):
        # 小图尚可放下，8K 输出需要额外的整图拼接缓冲。
        self.cuda.mem_get_info.return_value = (3800 * 2**20, 8 * 2**30)
        self.assertFalse(worker._prefer_offload(self.torch, (512, 384)))
        with patch.object(worker, "_enable_offload") as enable:
            first, second = self.serve("auto", size=(7680, 4320), count=2)
        self.assertEqual(first, second)
        self.assertTrue(first["offload"])
        self.assertEqual(first["device"], "Test GPU")
        self.assertEqual(first["peak_vram_mib"], 3237)
        self.load.assert_called_once_with(str(self.root), self.weights, "cpu")
        enable.assert_called_once_with(self.torch, self.pipeline)
        self.pipeline.vae.float.assert_not_called()
        self.pipeline.vae.to.assert_not_called()
        self.registry.use_backend.assert_not_called()

    def test_vram_budget_includes_normalization_and_padding(self):
        for size, pixels in [((300, 512), 1024**2), ((6000, 6000), 36000000),
                             ((8000, 2), 8000*1024), ((2, 8000), 8000*1024)]:
            with self.subTest(size=size):
                needed = 3584 * 2**20 + (pixels - 1024**2) * 32
                self.cuda.mem_get_info.return_value = (needed, 8 * 2**30)
                self.assertFalse(worker._prefer_offload(self.torch, size))
                self.cuda.mem_get_info.return_value = (needed - 1, 8 * 2**30)
                self.assertTrue(worker._prefer_offload(self.torch, size))
        self.cuda.memory_reserved.assert_not_called()

    def test_next_image_uses_resident_weights_and_cache_only_once(self):
        gib = 2**30
        self.cuda.memory_allocated.return_value = 2 * gib
        self.cuda.memory_reserved.return_value = 3 * gib
        for mode in ("auto", "cuda"):
            with self.subTest(mode=mode):
                self.pipeline.reset_mock()
                self.load.reset_mock()
                # 可用总量 4 GiB 足够复用小图。若误把驻留权重重复计入可用量，大图仍会被派发。
                self.cuda.mem_get_info.side_effect = [(4*gib, 8*gib), (gib, 8*gib), (gib, 8*gib)]
                first, second, large = self.serve(mode, sizes=[(512, 384), (1024, 1024), (6000, 6000)])
                self.assertEqual(first["device"], "Test GPU")
                self.assertEqual(second, first)
                self.assertTrue(large["oom"])
                self.assertIn("分层加载", large["error"])
                self.assertNotIn("fallback_cpu", large)
                self.load.assert_called_once_with(str(self.root), self.weights, "cuda")
                self.assertEqual(self.pipeline.call_count, 2)

    def test_missing_cuda_stats_keep_the_current_pipeline(self):
        self.cuda.mem_get_info.side_effect = [(6 * 2**30, 8 * 2**30), (1024, 8 * 2**30), (0, 0),
                                              RuntimeError("statistics unavailable")]
        self.cuda.memory_reserved.side_effect = AttributeError("not supported")
        replies = self.serve("auto", count=4)
        self.assertEqual(replies, [replies[0]] * 4)
        self.assertEqual(self.pipeline.call_count, 4)

    def test_offload_never_retries_offload_or_masks_invalid_weights(self):
        with patch.object(worker, "_enable_offload"):
            self.pipeline.side_effect = RuntimeError("CUDA out of memory")
            result, = self.serve("offload")
            self.assertTrue(result["fallback_cpu"])
            self.assertNotIn("oom", result)
            self.load.assert_called_once_with(str(self.root), self.weights, "cpu")
            self.cuda.mem_get_info.assert_not_called()
            self.cuda.mem_get_info.return_value = (2**30, 4 * 2**30)
            result, = self.serve("auto")
            self.assertTrue(result["fallback_cpu"])
            self.assertNotIn("oom", result)
            result, = self.serve("cuda")
            self.assertIn("CUDA out of memory", result["error"])
            self.assertNotIn("fallback_cpu", result)
            self.assertNotIn("oom", result)
            self.load.side_effect = ValueError("Invalid ConvRot weight")
            result, = self.serve("offload")
            self.assertNotIn("fallback_cpu", result)
            self.assertNotIn("oom", result)

    def test_offload_moves_only_current_block_and_keeps_vae_on_gpu(self):
        class Module:
            def eval(self):
                return self

        self.torch.nn.Module = Module
        transformer = self.pipeline.transformer
        blocks = [Mock(), Mock()]
        transformer.visual_transformer_blocks = blocks
        table = transformer.time_embed_table
        transformer.children.return_value = [transformer.visual_embeddings, blocks]
        self.pipeline._execution_device.type = "cuda"
        first, second = blocks
        for block in (first, second):
            block.named_parameters.return_value = [("weight", block.weight)]
            block.named_buffers.return_value = [("table", block.table)]
        with patch.object(worker, "_cuda_linears"):
            worker._enable_offload(self.torch, self.pipeline)
        transformer.to.assert_not_called()
        transformer.visual_embeddings.to.assert_called_once_with("cuda")
        table.to.assert_called_once_with("cuda")
        self.assertIs(transformer.time_embed_table, table.to.return_value)
        self.pipeline.vae.to.assert_called_once_with("cuda")
        first.weight.to.assert_not_called()
        blocks[0].forward("input")
        first.weight.to.assert_called_once_with("cuda")
        first.table.to.assert_called_once_with("cuda")
        second.weight.to.assert_not_called()
        second.table.to.assert_not_called()
        self.torch.func.functional_call.assert_called_once_with(
            first, dict(weight=first.weight.to.return_value, table=first.table.to.return_value),
            ("input",), {}, strict=True)

    def test_cpu_multiply_keeps_integer_precision_and_restores_kernels_on_error(self):
        class Tensor(np.ndarray):
            def float(self):
                return self.astype(np.float32)

            def int(self):
                return self.astype(np.int32)

            def add_(self, other):
                self += other

        quant = self.quantization
        functional = self.torch.nn.functional
        original = (quant._int8_matmul_accumulate, quant._rotate_activation, functional.scaled_dot_product_attention)
        # 最后一个乘积为 1，若按整段 FP32 求和，2^24 + 1 会损失精度。
        x = np.full((1, 1025), -128, dtype=np.int8).view(Tensor)
        x[0, -1] = 1
        with self.assertRaisesRegex(RuntimeError, "abort"), worker._cpu_kernels(self.torch):
            product = quant._int8_matmul_accumulate(x, x.T)
            self.assertEqual(product.item(), 2**24 + 1)
            raise RuntimeError("abort")
        self.assertEqual(original, (quant._int8_matmul_accumulate, quant._rotate_activation,
                                    functional.scaled_dot_product_attention))
