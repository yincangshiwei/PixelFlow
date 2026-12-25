"""对 uv 仅模拟命令结果。CUDA 探测脚本本身使用微型 torch 替身执行。"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.runtime import env_manager as env


def result(ok=True, stdout="", stderr=""):
    return subprocess.CompletedProcess([], 0 if ok else 1, stdout, stderr)


def nvidia(major=12, minor=8, cc=(8, 9)):
    return env.NvidiaGpuInfo(
        available=True, cuda_major=major, cuda_minor=minor, cuda_version=f"{major}.{minor}",
        compute_major=cc[0], compute_minor=cc[1], gpu_names=["GPU"],
    )


def plan(*args, device="auto"):
    with patch.object(env, "detect_nvidia_gpu", return_value=nvidia(*args)):
        return env.plan_torch_install(device=device)


class RuntimeInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        directories = patch.multiple(env.config, RUNTIME_DIR=self.root, RUNTIME_ENVS_DIR=self.root/"envs")
        directories.start()
        self.addCleanup(directories.stop)
        self.rt = env.RuntimeManager()
        self.good = dict(build="cuda", version="2.13.0+cu126", torchvision="0.28.0+cu126",
                         cuda_version="12.6", cuda_available=True, gpu_arch_ok=True)

    def install(self, selected=None):
        return self.rt.ensure_torch(
            uv_path="uv", python_exe="venv-python", torch_pkgs=["torch", "torchvision"],
            plan=selected or plan(), cwd=self.root, progress=None, model_id="ben2",
        )

    @unittest.skipUnless(sys.platform == "win32", "Windows 便携解释器")
    def test_project_python_first_except_explicit_selection(self):
        for patch_number in (9,16):
            exe = self.root / f"python/cpython-3.12.{patch_number}-windows-x86_64-none/python.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
        def found(path, **_):
            return env.PythonInfo(str(path), "3.12.16",3,12,True)
        with patch.object(env, "_probe_python", side_effect=found), patch.object(env.shutil, "which", return_value=None):
            self.assertEqual(Path(self.rt.discover_pythons(force=True)[0].path), exe)
            self.assertEqual(Path(self.rt.resolve_base_python().path), exe)
            self.rt.set_python_path(sys.executable)
            self.assertEqual(self.rt.resolve_base_python().path, sys.executable)

    def test_new_and_old_driver_headers_and_tag_selection(self):
        for label, version, tag in (("CUDA Version", "12.4", "cu124"),
                                    ("CUDA UMD Version", "13.4", "cu126")):
            with patch.object(env, "_nvidia_cache", None), patch.object(env.shutil, "which", return_value="smi"), \
                    patch.object(env, "_run", side_effect=[
                        result(stdout="RTX 4060 Laptop GPU, 617.71, 8.9, 8188"),
                        result(stdout=f"| {label}: {version} |"),
                    ]):
                p = env.plan_torch_install()
                self.assertEqual((p.cuda_tag, p.nvidia.cuda_version), (tag, version))
        self.assertEqual(plan(12, 8, (12, 0)).cuda_tag, "cu128")
        self.assertEqual(plan(12, 1).cuda_tag, "cu121")
        self.assertEqual(plan(device="cpu").index_url, f"{env.PYTORCH_WHL_BASE}/cpu")

    def test_cuda_sm86_on_sm89_requires_real_result(self):
        # subprocess 运行实际探测代码，get_arch_list 中没有 sm_89。
        fake = self.root / "torch.py"
        fake.write_text("""
__version__='2.13.0+cu126'
class version:
    cuda='12.6'
class cuda:
    is_available=lambda: True
    get_device_name=lambda _: 'RTX 4060'
    get_device_capability=lambda _: (8,9)
    get_arch_list=lambda: ['sm_86','sm_90']
class Tensor:
    def __add__(self,x): return self
    def sum(self): return self
    def item(self): return 4
def ones(n,device):
    assert device=='cuda'
    return Tensor()
""", encoding="utf-8")
        (self.root/"torchvision.py").write_text("__version__='0.28.0+cu126'", encoding="utf-8")
        with patch.dict(os.environ, {"PYTHONPATH":str(self.root), "PYTHONDONTWRITEBYTECODE":"1"}):
            probe = self.rt.probe_torch_build(sys.executable)
            self.assertTrue(probe["gpu_arch_ok"], probe)
            self.assertTrue(probe["cuda_available"])
            with fake.open("a", encoding="utf-8") as f:
                f.write("\ndef ones(*a,**k): raise RuntimeError('no kernel image')\n")
            probe = self.rt.probe_torch_build(sys.executable)
            self.assertFalse(probe["gpu_arch_ok"])
            self.assertFalse(probe["cuda_available"])
            self.assertIn("no kernel image", probe["error"])

    def test_kernel_failure_respects_device_preference(self):
        from core.matting import inference
        status = env.ModelEnvStatus("ben2", "test", ready=True, torch_build="cuda",
                                    torch_error="no kernel image")
        with patch.dict(inference._verified_model_envs, {}, clear=True), \
                patch.object(inference, "get_runtime_manager") as manager:
            # 没有磁盘就绪记录的旧环境仍依赖完整诊断中的内核检查结果。
            manager.return_value.get_model_env_status.side_effect = [env.ModelEnvStatus("ben2", "test"), status]
            inference._ensure_model_env_ready("ben2")
            self.assertEqual(inference._worker_device("ben2","auto"), "cpu")
            self.assertEqual(inference._worker_device("ben2","cpu"), "cpu")
            self.assertEqual(inference._worker_device("ben3","auto"), "auto")
            with self.assertRaisesRegex(inference.MattingError, "no kernel image"):
                inference._worker_device("ben2","cuda")

    def test_inference_only_preloads_core_imports_and_preserves_full_diagnostics(self):
        from core.matting import inference
        with patch.dict(inference._verified_model_envs, clear=True), \
                patch.object(inference, "get_runtime_manager", return_value=self.rt):
            for model in ("ben2", "ben3", "rmbg2"):
                with self.subTest(model=model):
                    all_names = self.rt.model_imports(model)
                    self.assertIn("torchvision", all_names)
                    self.assertIn("ben3" if model == "ben3" else "modelscope", all_names)
                    names = inference._worker_env(model, "cpu")["PF_MATTING_IMPORTS"]
                    self.assertEqual(set(names.split(",")), {"torch", "numpy", "PIL", "safetensors"})
                    self.assertEqual(self.rt.model_imports(model), all_names)
                    inference._verified_model_envs[model] = True
                    self.assertEqual(inference._worker_env(model, "cuda")["PF_MATTING_IMPORTS"], "")

    def test_cached_environment_still_requires_compatible_python(self):
        from core.matting import inference
        venv = self.rt.model_venv_dir("ben3")
        exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        exe.parent.mkdir(parents=True)
        exe.touch()
        (venv / "pyvenv.cfg").write_text("version_info = 3.12.16\n")
        (venv.parent / "env_meta.json").write_text('{"ready":true,"missing":[]}')
        self.assertIn("PIL", self.rt.model_imports("ben3"))
        self.assertIn("ben3", self.rt.model_imports("ben3"))
        with patch.dict(inference._verified_model_envs, clear=True), \
                patch.object(inference, "get_runtime_manager", return_value=self.rt), \
                patch.object(self.rt, "check_packages_in_python") as packages, \
                patch.object(self.rt, "probe_torch_build") as torch, \
                patch.object(env, "_probe_python") as probe:
            probe.return_value = env.PythonInfo(str(exe), "3.11.6", 3, 11, True)
            with self.assertRaisesRegex(inference.MattingError, "3.11"):
                inference._ensure_model_env_ready("ben3")
            probe.return_value = env.PythonInfo(str(exe), "3.12.16", 3, 12, True)
            self.assertEqual(inference._ensure_model_env_ready("ben3"), exe)
            self.assertNotIn("ben3", inference._verified_model_envs)
            packages.assert_not_called()
            torch.assert_not_called()

    def test_no_download_on_old_or_unknown_driver_or_failed_existing_kernel(self):
        with patch.object(self.rt, "probe_torch_build", return_value={}), patch.object(env, "_run") as run:
            for selected in (plan(12, 6, (12, 0)), plan(0, 0)):
                with self.assertRaisesRegex(RuntimeError, "暂停下载"):
                    self.install(selected)
            run.assert_not_called()
        with patch.object(self.rt, "probe_torch_build", return_value={**self.good, "cuda_available":False}), \
                patch.object(env, "_run") as run:
            with self.assertRaisesRegex(RuntimeError, "CUDA 运算失败"):
                self.install()
            run.assert_not_called()

    def test_healthy_cuda_reused_including_when_cpu_requested(self):
        for selected in (plan(), plan(device="cpu")):
            with patch.object(self.rt, "probe_torch_build", return_value=self.good), patch.object(env, "_run") as run:
                self.assertEqual(self.install(selected), ["torch==2.13.0+cu126", "torchvision==0.28.0+cu126"])
                self.assertEqual(selected.cuda_tag, "cu126")
                run.assert_not_called()

    def test_cpu_is_not_accepted_when_cuda_is_required(self):
        cpu = dict(version="2.13.0+cpu", torchvision="0.28.0+cpu", build="cpu")
        with patch.object(env, "detect_nvidia_gpu", return_value=env.NvidiaGpuInfo()), \
                patch.object(self.rt, "probe_torch_build", return_value=cpu), patch.object(env, "_run") as run:
            with self.assertRaisesRegex(RuntimeError, "未检测到"):
                self.install(env.plan_torch_install(device="cuda"))
            run.assert_not_called()

    def test_dry_run_and_single_mirror_index_only(self):
        with patch.object(self.rt, "probe_torch_build", side_effect=[{}, self.good]), \
                patch.object(env, "_run", return_value=result()) as run:
            self.install()
            dry, install = [r.args[0] for r in run.call_args_list]
            self.assertEqual(dry, install+["--dry-run"])
            self.assertIn(f"{env.sources.TORCH_MIRROR}/cu126", install)
            self.assertIn("--only-binary", install)

    def test_mirror_timeout_uses_same_flavor_on_official_index(self):
        with patch.object(self.rt, "probe_torch_build", side_effect=[{}, self.good]), \
                patch.object(env, "_run", side_effect=[result(False, stderr="TLS timeout"),result(),result()]) as run:
            self.install()
            mirror, official, install = [r.args[0] for r in run.call_args_list]
            self.assertEqual(official,install+["--dry-run"])
            self.assertIn(f"{env.sources.TORCH_MIRROR}/cu126", mirror)
            self.assertIn(f"{env.PYTORCH_WHL_BASE}/cu126", install)
            self.assertIn("--dry-run",mirror)

    def test_preflight_permission_failure_does_not_try_another_source(self):
        with patch.object(self.rt, "probe_torch_build", return_value={}), \
                patch.object(env,"_run",return_value=result(False,stderr="failed to fetch · Access denied (os error 5)")) as run:
            with self.assertRaisesRegex(RuntimeError,"拒绝") as exc:
                self.install()
            self.assertIn(str(self.root),str(exc.exception))
            run.assert_called_once()

    def test_network_failure_or_postinstall_mismatch_never_loops(self):
        for responses, pattern in [
            ([result(False, stderr="TLS timeout"), result(False, stderr="TLS timeout")], "TLS timeout"),
            ([result(), result(False, stderr="no space")], "no space"),
            ([result(), result()], "验证失败"),
        ]:
            with patch.object(self.rt, "probe_torch_build", side_effect=[{}, {**self.good, "cuda_version":"12.4"}]), \
                    patch.object(env, "_run", side_effect=responses) as run:
                with self.assertRaisesRegex(RuntimeError, pattern):
                    self.install()
                self.assertEqual(run.call_count, len(responses))

    def test_repair_relinks_matching_python_preserves_cuda_and_model_specs(self):
        venv = self.rt.model_venv_dir("ben3")
        exe = venv / ("Scripts/python.exe" if os.name=="nt" else "bin/python")
        exe.parent.mkdir(parents=True)
        exe.touch()
        (venv/"pyvenv.cfg").write_text("version_info = 3.12.7\n")
        old = env.PythonInfo(str(exe), "3.14.6", 3, 14, True)
        good = env.PythonInfo(str(exe), "3.12.16", 3, 12, True)
        with patch.object(env, "_probe_python", return_value=old):
            status = self.rt.get_model_env_status("ben3", force=True)
            self.assertEqual(status.fail_kind, "python")
            self.assertIn("3.12", status.detail)
            self.assertIn("3.14", status.detail)
        with patch.object(env, "refresh_process_path"), \
                patch.object(self.rt, "resolve_uv", return_value=env.UvInfo(path="uv", found=True)), \
                patch.object(self.rt, "resolve_base_python", return_value=None), \
                patch.object(self.rt, "resolve_git", return_value=env.GitInfo(found=True)), \
                patch.object(env, "detect_vc_redist", return_value=SimpleNamespace(applicable=False, level="ok")), \
                patch.object(env, "detect_nvidia_gpu", return_value=nvidia()), \
                patch.object(env, "_probe_python", side_effect=[old, good, good, good]), \
                patch.object(self.rt, "probe_torch_build", return_value=self.good), \
                patch.object(self.rt, "check_packages_in_python", return_value=([], ["ben3"], "")), \
                patch.object(env, "_run", return_value=result()) as run:
            status = self.rt.ensure_model_env("ben3")
            self.assertTrue(status.ready)
            relink, deps = [r.args[0] for r in run.call_args_list]
            self.assertIn("--allow-existing", relink)
            self.assertIn("3.12", relink)
            self.assertIn("torch==2.13.0+cu126", deps)
            self.assertIn("transformers>=4.56,<5", deps)
            self.assertNotIn("--upgrade", deps)
            self.assertIn("ben3", env._normalize_check_names(deps))
            self.assertEqual(env._import_name_for("opencv-python"), "cv2")
            with patch.object(env, "get_runtime_manager", return_value=self.rt):
                self.assertIn("--dry-run", env.build_ai_setup_prompt("ben3"))
