"""ImageSR 环境要求与安装命令验证，测试不联网。"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from core.runtime import imagesr_env as sr
from core.runtime.env_manager import NvidiaGpuInfo, PythonInfo, TorchInstallPlan, PYTORCH_WHL_BASE


def report(errors=None, version="2.13.0+cu126"):
    line = json.dumps({"torch": version, "errors": errors or {}})
    return subprocess.CompletedProcess([], 0, "loaded\nPF_IMAGESR=" + line + "\n", "")


class ImageSrEnvironment(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rt = Mock()
        self.rt.model_env_dir.return_value = self.root / "imagesr"
        self.rt.model_venv_dir.return_value = self.root / "imagesr/.venv"
        self.rt.model_python.return_value = self.root / "imagesr/.venv/Scripts/python.exe"
        self.rt.resolve_base_python.return_value = None
        self.rt.resolve_uv.return_value = SimpleNamespace(found=True, path="uv")
        self.rt.get_vc_redist.return_value = SimpleNamespace(applicable=True, ok=True)
        self.rt.ensure_torch.return_value = ["torch==2.13.0+cu126"]
        self.rt.probe_torch_build.return_value = {}
        self.rt.pip_index_args.return_value = ["-i", "https://example.invalid/simple"]
        self.cpu = TorchInstallPlan(flavor="cpu", index_url=f"{PYTORCH_WHL_BASE}/cpu")
        self.enterContext(patch.dict(os.environ, CUDA_VISIBLE_DEVICES="0"))
        self.progress = Mock()
        for name, value in (
            ("download_file", None),
            ("get_runtime_manager", self.rt),
            ("_probe_python", PythonInfo("python", "3.12.0", 3, 12, True)),
            ("_run", report()),
            ("plan_torch_install", TorchInstallPlan(
                flavor="cuda", cuda_tag="cu126", nvidia=NvidiaGpuInfo(available=True, compute_major=8),
            )),
        ):
            restore = patch.object(sr, name, return_value=value)
            setattr(self, name, restore.start())
            self.addCleanup(restore.stop)

    def test_auto_prefers_cuda_with_verified_wheel_and_runtime_imports(self):
        self.assertEqual(sr.install(self.progress), {"cpu": True, "cuda": True, "torch": "2.13.0+cu126"})
        self.plan_torch_install.assert_called_once_with(force_detect=True, device="auto")
        create, deps, verify = [call.args[0] for call in self._run.call_args_list]
        self.assertIn("3.12", create)
        self.assertEqual(create[-1], str(self.root/"imagesr/.venv"))
        self.assertIn("torch==2.13.0+cu126", deps)
        self.assertIn("comfy-kitchen==0.2.44", deps)
        self.download_file.assert_called_once()
        path, sources, size, digest, _ = self.download_file.call_args.args
        self.assertIn(str(path), deps)
        self.assertEqual(path.parent, self.root / "imagesr/packages")
        self.assertEqual(path.name, sr.WHEEL)
        self.assertTrue(sources[0][1].startswith("https://modelscope.cn/models/"))
        self.assertTrue(sources[-1][1].endswith("/python/"+sr.WHEEL))
        self.assertEqual(size, 23416)
        self.assertRegex(digest, r"^[a-f0-9]{64}$")
        self.assertIn("https://example.invalid/simple", deps)
        self.assertNotIn("torchvision",deps)
        self.assertIn("-I", verify)
        self.assertIn("load_quantized_pipeline", verify[-3])
        self.assertIn("_check_cuda", verify[-3])
        self.assertIn("_cpu_kernels", verify[-3])
        self.assertIn("w4a8_int8_linear", verify[-3])
        self.assertTrue(Path(verify[-2]).is_file())
        self.assertEqual(json.loads(verify[-1])["comfy-kitchen"], "0.2.44")
        compile(verify[-3], "<imagesr-probe>", "exec")

    def test_auto_installs_cpu_before_download_when_gpu_unavailable_or_incompatible(self):
        self.rt.ensure_torch.return_value = ["torch==2.13.0+cpu"]
        self._run.return_value = report({"cuda": "CUDA 不可用"}, "2.13.0+cpu")
        for plan in (
            self.cpu,
            TorchInstallPlan(flavor="cuda", driver_ok=False, driver_hint="驱动版本过低"),
            TorchInstallPlan(flavor="cuda", nvidia=NvidiaGpuInfo(available=True, compute_major=7)),
        ):
            with self.subTest(plan=plan):
                self.plan_torch_install.side_effect = [plan, self.cpu]
                state = sr.install(self.progress)
                self.assertEqual(state, {"cpu": True, "cuda": False, "torch": "2.13.0+cpu"})
                args = self.rt.ensure_torch.call_args.kwargs
                self.assertEqual(args["plan"].index_url, f"{PYTORCH_WHL_BASE}/cpu")
                self.assertEqual(args["torch_pkgs"], ["torch>=2.6"])
                self.assertIn("torch==2.13.0+cpu", self._run.call_args_list[-2].args[0])
                self.assertIn("可用设备 CPU", self.progress.call_args.args[-1])

    def test_hidden_gpu_respects_auto_and_explicit_cuda(self):
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
        cuda = self.plan_torch_install.return_value
        self.plan_torch_install.side_effect = [cuda, self.cpu, cuda]
        self.assertIs(sr._install_plan("auto", self.progress), self.cpu)
        with self.assertRaisesRegex(RuntimeError, "CUDA_VISIBLE_DEVICES"):
            sr.install(self.progress, "cuda")
        self.download_file.assert_not_called()

    def test_cpu_can_keep_cuda_build_even_if_no_cuda_device(self):
        self.plan_torch_install.return_value = self.cpu
        self.rt.probe_torch_build.return_value = dict(version="2.13.0+cu126", build="cuda", cuda_available=False)
        self._run.return_value = report({"cuda": "no kernel image"})
        self.assertTrue(sr.install(self.progress, "cpu")["cpu"])
        self.plan_torch_install.assert_called_once_with(force_detect=True, device="cpu")
        self.rt.ensure_torch.assert_not_called()
        self.assertIn("torch==2.13.0+cu126", self._run.call_args_list[-2].args[0])

    def test_auto_can_keep_installed_cuda_wheel_after_failed_kernel_check(self):
        self.rt.ensure_torch.side_effect = RuntimeError("CUDA 运算失败")
        self.rt.probe_torch_build.return_value = dict(version="2.13.0+cu126", build="cuda",
                                                     cuda_version="12.6", cuda_available=False)
        self._run.return_value = report({"cuda": "no kernel image"})
        self.assertFalse(sr.install(self.progress)["cuda"])
        with self.assertRaisesRegex(RuntimeError, "CUDA 运算失败"):
            sr.install(self.progress, "cuda")
        self.download_file.assert_called_once()

    def test_failed_torch_download_cannot_accept_missing_or_wrong_build(self):
        self.rt.ensure_torch.side_effect = RuntimeError("下载失败")
        for current in ({}, dict(build="cpu", version="2.13.0+cpu"),
                        dict(build="cuda", version="2.5.1+cu126", cuda_version="12.6"),
                        dict(build="cuda", version="2.7.1+cu118", cuda_version="11.8")):
            with self.subTest(current=current), self.assertRaisesRegex(RuntimeError, "下载失败"):
                self.rt.probe_torch_build.return_value = current
                sr.install(self.progress)
        self.download_file.assert_not_called()

    def test_verification_uses_only_successful_devices_and_honors_explicit_selection(self):
        self.assertTrue(sr.verify(self.progress, "cpu")["cuda"])
        self.assertIn("可用设备 CUDA BF16、CPU", self.progress.call_args.args[-1])
        self._run.return_value = report({"cuda": "不支持 BF16"})
        self.assertFalse(sr.verify(self.progress)["cuda"])
        with self.assertRaisesRegex(RuntimeError, "BF16"):
            sr.verify(self.progress, "cuda")
        self._run.return_value = report({"cpu": "CPU 算子不可用"})
        self.assertFalse(sr.verify(self.progress)["cpu"])
        with self.assertRaisesRegex(RuntimeError, "CPU 算子不可用"):
            sr.verify(self.progress, "cpu")
        self._run.return_value = report({"cpu": "CPU 算子不可用", "cuda": "不支持 BF16"})
        with self.assertRaisesRegex(RuntimeError, "CPU 算子不可用.*BF16"):
            sr.verify(self.progress)

    def test_bad_probe_or_device_is_never_marked_ready(self):
        self._run.return_value = subprocess.CompletedProcess([], 0, "ok", "")
        with self.assertRaisesRegex(RuntimeError, "校验结果"):
            sr.verify(self.progress)
        with self.assertRaises(ValueError):
            sr.install(self.progress, "invalid")
        self.plan_torch_install.assert_not_called()

    def test_no_download_on_incompatible_device_or_python(self):
        self.plan_torch_install.return_value.nvidia.compute_major = 7
        with self.assertRaisesRegex(RuntimeError, "BF16"):
            sr.install(self.progress, "cuda")
        self._run.assert_not_called()
        self._probe_python.return_value = PythonInfo("py", "3.11.0",3,11,True)
        with self.assertRaisesRegex(RuntimeError, "3.12"):
            sr.verify(self.progress)
        self._run.assert_not_called()

    def test_failed_import_reports_actual_error(self):
        self._run.return_value = subprocess.CompletedProcess([], 1, "", "missing package")
        with self.assertRaisesRegex(RuntimeError, "missing package"):
            sr.verify(self.progress)
        self.rt.resolve_uv.assert_not_called()
