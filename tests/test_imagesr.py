"""ImageSR 的离线边界测试。推理和 HTTP 使用替身，图像、摘要及文件版本走真实实现。"""
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from core.upscale import imagesr
from core.upscale.imagesr_plan import buffer_bytes, check_output
from engine.adapters import imagesr as assets
from engine.adapters.runtime import Runtime
from engine.adapters.state import atomic_json
from engine.features.registry import Features


class ImageSrTests(unittest.TestCase):
    def test_cpu_does_not_require_nvidia_or_dlss_files(self):
        from core.upscale import hardware_gate as gate
        self.addCleanup(gate.clear_cache)
        with patch.object(gate.sys, "platform", "win32"), patch.object(gate, "detect_upscale_gpus") as gpus, \
                patch.object(gate, "inspect_bundle") as bundle:
            result = gate.check_engine("imagesr", force=True, allow_unverified_gpu=False)
            self.assertTrue(result.usable)
            gpus.assert_not_called()
            bundle.assert_not_called()

    def test_old_dlss_preset_and_strict_imagesr_parameters(self):
        normalize = Features().normalizer("upscale")
        old = normalize({"engine": "dlss5", "engines": {"dlss5": {"protect_alpha": True}}})
        self.assertEqual(old["engine"], "dlss5")
        self.assertTrue(old["engines"]["dlss5"]["protect_alpha"])
        self.assertEqual(old["engines"]["imagesr"], {"factor": "2", "creativity": 2})
        for factor, creativity in (("1", 0), ("2", 2), ("4", 8)):
            params = dict(factor=factor, creativity=creativity)
            result = normalize({"engine": "imagesr", "engines": {"imagesr": params}})
            self.assertEqual(result["engine"], "imagesr")
            self.assertEqual(result["engines"]["imagesr"], params)
        for invalid in ({"factor": "3"}, {"factor": 2}, {"creativity": -1}, {"creativity": 9},
                        {"creativity": True}, {"creativity": 1.5}, {"unknown": 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize({"engine": "imagesr", "engines": {"imagesr": invalid}})

    def test_square_and_portrait_no_longer_have_dlss_limits(self):
        params = dict(factor="2", creativity=2)
        with patch.object(imagesr, "_infer") as worker:
            for size in ((3000, 3000), (4000, 2000), (2000, 4000), (3840, 2160)):
                with self.subTest(size=size), self.assertRaises(InterruptedError):
                    imagesr.upscale(SimpleNamespace(size=size), params, None, None, None,
                                    cancelled=lambda: True, available_memory=4*1024**3)
            with self.assertRaisesRegex(ValueError, "图像缓冲.*512 MiB"):
                imagesr.upscale(SimpleNamespace(size=(3000, 3000)), params, None, None, None,
                                available_memory=2*1024**3)
            with self.assertRaisesRegex(ValueError, "成品超过"):
                imagesr.upscale(SimpleNamespace(size=(5000, 5000)), params, None, None, None)
            worker.assert_not_called()

    def test_memory_and_format_boundaries_include_padded_tiles(self):
        source, output = (3000, 3000), (6000, 6000)
        required = 40*3000**2 + 64*6000**2 + 512*1024**2
        check_output(source, output, "png", required)
        check_output(source, output, "png", None)
        with self.assertRaisesRegex(ValueError, "可用"):
            check_output(source, output, "png", required-1)
        for size in ((8000, 1), (1, 8000)):
            self.assertEqual(buffer_bytes(size, size), 40*8000 + 64*8000*1024)
        with self.assertRaisesRegex(ValueError, "无法读取可用内存"):
            check_output((50000, 50), (100000, 100), "png", None)
        check_output((50000, 50), (100000, 100), "png", 10*1024**3)
        for fmt, edge in (("jpg", 65500), ("webp", 16383)):
            check_output((edge, 128), (edge, 128), fmt, None)
            with self.assertRaisesRegex(ValueError, str(edge)):
                check_output((128, edge+1), (128, edge+1), fmt, None)
            check_output((128, edge+1), (128, edge+1), "png", None)
        with patch.object(Image, "MAX_IMAGE_PIXELS", 6000**2):
            check_output(source, output, "png", required)
            with self.assertRaisesRegex(ValueError, "成品超过"):
                check_output((3000, 3001), (6000, 6002), "png", None)

    def test_batch_budget_uses_padded_output_and_clamps_to_available_share(self):
        from engine.adapters.image_budget import image_cost
        from engine.adapters.output_files import file_stamp
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "narrow.png"
            Image.new("RGB", (32, 4000)).save(path)
            target = SimpleNamespace(source=path, source_stamp=file_stamp(path), members=())
            params = dict(engine="imagesr", engines={"imagesr": {"factor":"2"}})
            needed = 40*32*4000 + 64*1024*8000
            for budget in (100*1024**2, 1024**3):
                self.assertEqual(image_cost(target, budget, "upscale", params), min(needed, budget))

    def test_rgb_worker_and_source_alpha_recombined_without_changing_original(self):
        source = Image.new("RGBA", (3, 2), (100, 10, 0, 0))
        alpha = Image.frombytes("L", source.size, bytes([0, 40, 127, 128, 200, 255]))
        source.putalpha(alpha)
        before = source.tobytes()

        def generate(_python, _weights, _identity, task, _cancelled):
            with Image.open(task["source"]) as rgb:
                self.assertEqual(rgb.mode, "RGB")
                self.assertEqual(rgb.size, source.size)
                self.assertEqual(rgb.format, "PNG")
                self.assertEqual(rgb.tobytes(), source.convert("RGB").tobytes())
            self.assertEqual(task["creativity"], 8)
            size = tuple(n * task["factor"] for n in source.size)
            Image.new("RGB", size, (50, 60, 70)).save(task["output"])
            return {"backend": "offline"}

        with patch.object(imagesr, "_infer", side_effect=generate):
            for factor in (1, 2, 4):
                with self.subTest(factor=factor):
                    params = dict(factor=str(factor), creativity=8)
                    result, info = imagesr.upscale(source, params, None, None, None)
                    self.assertEqual(result.size, (3 * factor, 2 * factor))
                    self.assertEqual(result.getpixel((0, 0))[:3], (50, 60, 70))
                    expected = alpha.resize(result.size, Image.Resampling.LANCZOS)
                    self.assertEqual(result.getchannel("A").tobytes(), expected.tobytes())
                    self.assertTrue(info["alpha"])
                    self.assertEqual(info["factor"], factor)
            result, info = imagesr.upscale(source.convert("RGB"), params, None, None, None)
            self.assertEqual(result.mode, "RGB")
            self.assertFalse(info["alpha"])
        self.assertEqual(source.tobytes(), before)

    def test_worker_output_must_match_requested_size_and_mode(self):
        source = Image.new("RGB", (3, 2))
        for mode, size in (("RGB", (6, 5)), ("L", (6, 4))):
            def malformed(_python, _weights, _identity, task, _cancelled):
                Image.new(mode, size).save(task["output"])
                return {}
            with self.subTest(mode=mode, size=size), patch.object(imagesr, "_infer", side_effect=malformed):
                with self.assertRaisesRegex(ValueError, "尺寸或颜色模式"):
                    imagesr.upscale(source, dict(factor="2", creativity=2), None, None, None)


class ImageSrDeviceTests(unittest.TestCase):
    def setUp(self):
        self.children = []
        self.modes = []

        def spawn(command, **kwargs):
            self.modes.append(command[-1])
            if self.children:
                self.children[-1].wait.assert_called_once()
            child = Mock()
            child.poll.return_value = None
            self.children.append(child)
            return child

        self.enterContext(patch.object(imagesr.subprocess, "Popen", side_effect=spawn))
        self.enterContext(patch.object(imagesr.threading, "Timer"))
        self.request = self.enterContext(patch.object(imagesr, "_request"))
        self.addCleanup(imagesr.shutdown)

    def infer(self, mode="auto", cpu=True, cancelled=lambda: False):
        return imagesr._infer("python", "weights", {"device":mode, "cpu":cpu, "cuda":True},
                              {"size":(512,384)}, cancelled)

    def test_only_matching_environment_and_weight_versions_reuse_the_worker(self):
        self.request.return_value = dict(device="GPU")
        for env, model in (("a","1"), ("a","1"), ("b","1"), ("b","2"), ("b","2")):
            identity = dict(device="auto", cpu=True, cuda=True, files={"python":env, "weights":model})
            imagesr._infer("python", "weights", identity, {"size":(512,384)}, lambda: False)
        self.assertEqual(self.modes, ["auto"] * 3)

    def test_oom_uses_offload_before_cpu_and_reuses_it_until_device_change(self):
        hybrid = dict(device="GPU", offload=True, peak_vram_mib=1100)
        self.request.side_effect = [dict(error="OOM", oom=True, fallback_cpu=True),
                                    hybrid, hybrid, dict(device="CPU")]
        self.assertIn("系统内存", self.infer()["warning"])
        self.assertTrue(self.infer()["offload"])
        self.assertEqual(self.infer("cpu")["device"], "CPU")
        self.assertEqual(self.modes, ["auto", "offload", "cpu"])

    def test_offload_failure_can_only_use_cpu_once_in_auto_mode(self):
        self.request.side_effect = [dict(error="OOM", oom=True), dict(error="OOM", fallback_cpu=True),
                                    dict(device="CPU")]
        self.assertIn("CPU", self.infer()["warning"])
        self.assertEqual(self.modes, ["auto", "offload", "cpu"])
        self.request.side_effect = [dict(error="unsupported CUDA", fallback_cpu=True),
                                    dict(error="out of RAM", fallback_cpu=True)]
        with self.assertRaisesRegex(RuntimeError, "out of RAM"):
            self.infer()
        self.assertEqual(self.modes[-2:], ["auto", "cpu"])

    def test_forced_cuda_and_failed_cpu_verification_never_switch_to_cpu(self):
        for mode, cpu in (("cuda", True), ("auto", False)):
            with self.subTest(mode=mode):
                self.request.side_effect = [dict(error="OOM", oom=True), dict(error="OOM", fallback_cpu=True)]
                with self.assertRaisesRegex(RuntimeError, "OOM"):
                    self.infer(mode, cpu)
                self.assertEqual(self.modes[-2:], ["cuda", "offload"])

    def test_cancel_during_retry_and_corrupt_model_do_not_start_more_workers(self):
        self.request.return_value = dict(error="OOM", oom=True)
        with self.assertRaises(InterruptedError):
            self.infer(cancelled=lambda: bool(self.children))
        self.request.return_value = dict(error="invalid weights")
        with self.assertRaisesRegex(RuntimeError, "invalid weights"):
            self.infer()
        self.assertEqual(self.modes, ["auto", "auto"])
        self.assertIsNone(imagesr._process)

    def test_auto_cpu_allows_time_for_multiple_tiles(self):
        self.assertEqual(imagesr._timeout((1024,768), "auto"), 1800)
        self.assertEqual(imagesr._timeout((1025,768), "cpu"), 3600)
        self.assertEqual(imagesr._timeout((2048,2048), "auto"), 9 * 1800)
        self.assertEqual(imagesr._timeout((2048,2048), "cuda"), 1800)


class ImageSrAssetsTests(unittest.TestCase):
    payload = b"tiny fixture"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.model = assets.ImageSR(self.root)
        self.progress = Mock()
        self.enterContext(patch.object(assets, "sys", SimpleNamespace(platform="win32")))
        files = {assets.WEIGHT: (len(self.payload), hashlib.sha256(self.payload).hexdigest())}
        self.enterContext(patch.object(assets, "FILES", files))
        self.open_url = self.enterContext(patch.object(assets, "urlopen"))
        self.enterContext(patch("core.runtime.model_download.time.sleep"))

    def environment(self):
        for name in self.model.versions(False):
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"offline")
        atomic_json(self.model.env_meta, self.model.versions(False))

    @staticmethod
    def response(data, status=200, content_range=""):
        body = io.BytesIO(data)
        body.status = status
        body.headers = {"Content-Range": content_range}
        return body

    def test_missing_environment_blocks_download_and_never_falls_back_to_dlss_placeholder(self):
        runtime = Runtime(self.root)
        runtime.isolated = True
        runtime.settings["placeholder"] = True
        options = dict(engine="imagesr")
        with self.assertRaisesRegex(ValueError, "ImageSR"):
            Features(runtime).preflight("upscale", options)
        with self.assertRaisesRegex(ValueError, "ImageSR"):
            runtime.snapshot("upscale", options)
        with self.assertRaisesRegex(ValueError, "ImageSR"):
            self.model.download(self.progress)
        self.open_url.assert_not_called()
        self.assertFalse(self.model.model.exists())

    def test_snapshot_uses_verified_versions_once_and_rejects_changed_files(self):
        self.environment()
        self.model.model.mkdir(parents=True)
        weight = self.model.model / assets.WEIGHT
        weight.write_bytes(self.payload)
        self.model.verify_model(self.progress)
        rt = Runtime(self.root)
        rt.isolated = True
        with patch.object(rt.imagesr, "versions", wraps=rt.imagesr.versions) as versions:
            files = rt.snapshot("upscale", {"engine":"imagesr"})["files"]
            self.assertEqual(versions.call_count, 2)
        self.assertEqual(files, {**self.model.versions(False), **self.model.versions(True)})
        for path in (weight, self.model.python):
            with self.subTest(path=path), patch.object(imagesr, "shutdown") as release:
                path.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "ImageSR"):
                    rt.require_upscale("imagesr")
                release.assert_called_once_with()
                if path == weight:
                    weight.write_bytes(self.payload)
                    self.model.verify_model(self.progress)

    def test_legacy_cuda_environment_and_new_device_metadata_follow_shared_setting(self):
        self.environment()
        self.model.model.mkdir(parents=True)
        (self.model.model / assets.WEIGHT).write_bytes(self.payload)
        self.model.verify_model(self.progress)
        rt = Runtime(self.root)
        rt.isolated = True
        self.assertEqual(rt.get()["imagesr"]["device"], "cuda")
        options = {"engine": "imagesr"}
        before = rt.snapshot("upscale", options)
        self.assertEqual(before["device"], "auto")
        rt.settings["device"] = "cpu"
        self.assertEqual(rt.get()["imagesr"]["device"], "cpu")
        self.assertNotEqual(before, rt.snapshot("upscale", options))
        info = dict(cuda=False, cpu=True, torch="2.13.0+cpu")
        with patch("core.runtime.imagesr_env.verify", return_value=info):
            self.model.maintain("verify_imagesr", self.progress, "cpu")
        rt.settings["device"] = "auto"
        status = rt.get()["imagesr"]
        self.assertTrue(status["ready"] and status["weights"])
        self.assertEqual(status["device"], "cpu")
        self.assertEqual(status["torch"], info["torch"])
        self.assertNotEqual(before, rt.snapshot("upscale", options))
        rt.settings["device"] = "cuda"
        self.assertFalse(rt.get()["imagesr"]["ready"])
        with self.assertRaisesRegex(ValueError, "CUDA"):
            rt.require_upscale("imagesr")
        # 切回自动无需重新安装依赖或下载权重。
        rt.settings["device"] = "auto"
        rt.require_upscale("imagesr")
        self.model.python.write_bytes(b"changed")
        self.assertFalse(rt.get()["imagesr"]["ready"])

    def test_install_persists_both_capabilities_and_rejects_failed_cpu(self):
        self.environment()
        env = dict(cuda=True, cpu=False, torch="2.13.0+cu126")
        with patch("core.runtime.imagesr_env.install", return_value=env) as install:
            self.model.maintain("install_imagesr", self.progress, "cuda")
            install.assert_called_once_with(self.progress, device="cuda")
        self.assertTrue(self.model.status("auto")["ready"])
        self.assertEqual(self.model.status("cuda")["device"], "cuda")
        self.assertFalse(self.model.status("cpu")["ready"])
        for invalid in ({"cpu": "false"}, {"cuda": 1}, {"cuda": False}, {"torch": None}):
            atomic_json(self.model.env_meta, dict(files=self.model.versions(False), **{**env, **invalid}))
            self.assertFalse(self.model.status()["ready"])

    def test_short_download_resumes_and_snapshot_expires_after_change(self):
        self.environment()
        self.assertTrue(self.model.status()["ready"])
        with self.assertRaisesRegex(ValueError, "模型"):
            self.model.snapshot()
        self.open_url.side_effect = [self.response(self.payload[:4]),
                                     self.response(self.payload[4:], 206, "bytes 4-11/12")]
        self.model.download(self.progress)
        first, second = [call.args[0] for call in self.open_url.call_args_list]
        self.assertTrue(first.full_url.startswith("https://modelscope.cn/models/kandinskylab/"))
        self.assertTrue(second.full_url.startswith("https://hf-mirror.com/"))
        self.assertIsNone(first.get_header("Range"))
        self.assertEqual(second.get_header("Range"), "bytes=4-")
        weight = self.model.model / assets.WEIGHT
        self.assertEqual(weight.read_bytes(), self.payload)
        self.assertIn(str(weight), self.model.snapshot()["files"])
        weight.write_bytes(self.payload + b"!")
        self.assertFalse(self.model.status()["weights"])
        with self.assertRaisesRegex(ValueError, "模型"):
            self.model.snapshot()

    def test_wrong_range_or_checksum_cannot_publish_weights(self):
        self.environment()
        self.open_url.side_effect = [self.response(self.payload[:4])] + [
            self.response(self.payload[4:], 206, "bytes 3-10/12") for _ in range(3)]
        with self.assertRaisesRegex(ValueError, "范围"):
            self.model.download(self.progress)
        self.assertFalse(self.model.model_meta.exists())
        self.open_url.side_effect = [self.response(b"x" * len(self.payload))]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.model.download(self.progress)
        self.assertFalse(self.model.model_meta.exists())
        self.assertFalse(self.model.status()["weights"])

    def test_repeated_network_failure_stops_without_verification(self):
        self.environment()
        self.open_url.side_effect = OSError("offline")
        with self.assertRaisesRegex(ValueError, "连接失败"):
            self.model.download(self.progress)
        self.assertEqual(self.open_url.call_count, 4)
        self.assertFalse(self.model.model_meta.exists())
