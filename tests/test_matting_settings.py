"""只在临时目录保存设置。用模拟的常驻模型检查何时需要释放。"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from engine.adapters.runtime import Runtime
from engine.adapters.state import atomic_json, current_version


class MattingSettingsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runtime = Runtime(Path(tmp.name))
        self.runtime.isolated = True

        def stub(target):
            override = patch(target)
            self.addCleanup(override.stop)
            return override.start()

        self.cache = stub("core.runtime.env_manager.get_runtime_manager").return_value.invalidate_caches
        self.release = stub("core.matting.inference.clear_model_cache")
        # 默认是 BEN3，当前预设实际用 BEN2。
        stub("core.matting.inference.resident_matting_model").return_value = ({"model":"ben2","device":"cpu"}, 1)
        stub("core.matting.model_manager.get_matting_manager")
        self.imagesr = stub("core.upscale.imagesr.shutdown")
        self.dlss = (stub("core.upscale.dlss5.shutdown_upscale_sessions"),
                     stub("core.upscale.upscale_settings.reset_cache"),
                     stub("core.upscale.hardware_gate.clear_cache"))

    def test_unrelated_and_unchanged_settings_keep_resident_model(self):
        rt = self.runtime
        for patch_ in ({"mirror":"", "proxy":""}, {"placeholder":True, "skipGpu":True},
                       {"enginePath":str(rt.root)}, {"ben3":str(rt.root)}, {"device":"auto", "ben2":""}):
            rt.update(patch_)
        self.release.assert_not_called()
        self.cache.assert_not_called()
        restored = Runtime(rt.data)
        self.assertEqual(restored.settings, rt.settings)
        saved = json.loads((rt.profile.parent/"runtime_settings.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["pip_index_url"], saved["github_proxy"]), ("", ""))

    def test_only_changed_upscale_settings_release_the_affected_engine(self):
        rt = self.runtime
        rt.scan["dlss"] = dict(verified=True)
        with patch.object(rt, "_check_model"):
            for patch_ in ({"mirror":"", "proxy":""}, {"model":"ben2", "ben2":str(rt.root)},
                           {"enginePath":"", "skipGpu":False, "placeholder":False, "device":"auto"}):
                rt.update(patch_)
        self.assertIn("dlss", rt.scan)
        for reset in (self.imagesr, *self.dlss):
            reset.assert_not_called()
        for patch_ in ({"placeholder":True}, {"enginePath":str(rt.root)}, {"skipGpu":True}):
            with self.subTest(change=patch_):
                rt.scan["dlss"] = dict(verified=True)
                rt.update(patch_)
                self.assertEqual("dlss" in rt.scan, "placeholder" in patch_)
                self.imagesr.assert_not_called()
                for reset in self.dlss:
                    reset.assert_called_once_with()
                    reset.reset_mock()

    def test_unrelated_save_failure_restores_settings_and_keeps_both_engines(self):
        rt = self.runtime
        previous = rt.settings.copy()
        rt.scan["dlss"] = dict(verified=True)

        def write(path, record):
            if path == rt.profile:
                raise OSError("profile unavailable")
            atomic_json(path, record)

        with patch("engine.adapters.runtime.atomic_json", side_effect=write):
            with self.assertRaisesRegex(OSError, "profile unavailable"):
                rt.update({"mirror":"", "skipGpu":False})
        self.assertEqual(rt.settings, previous)
        saved = json.loads((rt.profile.parent/"runtime_settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["pip_index_url"], previous["mirror"])
        self.assertIn("dlss", rt.scan)
        for reset in (self.imagesr, *self.dlss):
            reset.assert_not_called()

    def test_dlss_preflight_rejects_expired_binaries_and_releases_sessions(self):
        rt = self.runtime
        path = rt.root/"worker.dll"
        path.write_bytes(b"verified")
        file = dict(path=str(path), version_id=current_version(path), match=True)
        rt.scan["dlss"] = dict(verified=True, ready=True, files=[file])
        bundle = SimpleNamespace(files=[SimpleNamespace(path=str(path))])
        with patch("core.upscale.dlss5.preflight", return_value=(None, bundle)):
            rt.require_upscale()
            for reset in self.dlss:
                reset.assert_not_called()
            path.write_bytes(b"new")
            with self.assertRaisesRegex(ValueError, "重新校验"):
                rt.require_upscale()
        self.assertNotIn("dlss", rt.scan)
        self.imagesr.assert_not_called()
        for reset in self.dlss:
            reset.assert_called_once_with()

    def test_dlss_preflight_requires_the_same_bundle_and_completed_verification(self):
        rt = self.runtime
        path = rt.root/"worker.dll"
        path.write_bytes(b"verified")
        file = dict(path=str(path), version_id=current_version(path), match=None)
        rt.scan["dlss"] = dict(verified=True, ready=True, files=[file])
        bundle = SimpleNamespace(files=[SimpleNamespace(path=str(rt.root/"other.dll"))])
        with patch("core.upscale.dlss5.preflight", return_value=(None, bundle)):
            with self.assertRaisesRegex(ValueError, "校验本次"):
                rt.require_upscale()
            file["match"] = True
            with self.assertRaisesRegex(ValueError, "重新校验"):
                rt.require_upscale()
        self.assertNotIn("dlss", rt.scan)

    def test_verification_discards_old_session_even_if_check_fails(self):
        rt = self.runtime
        for action in ("verify_imagesr", "verify"):
            rt.scan["dlss"] = dict(verified=True)
            with self.subTest(action=action), \
                    patch("engine.adapters.runtime.subprocess.Popen", side_effect=OSError("cannot start")), \
                    patch.object(rt, "_progress") as progress:
                rt._work(action, "ben3")
                self.assertEqual(progress.call_args.kwargs["status"], "failed")
                self.assertEqual("dlss" in rt.scan, action == "verify_imagesr")
                self.assertEqual(self.imagesr.call_count, int(action == "verify_imagesr"))
                self.imagesr.reset_mock()
                for reset in self.dlss:
                    self.assertEqual(reset.call_count, int(action == "verify"))

    def test_model_environment_and_maintenance_still_release(self):
        rt = self.runtime
        python = rt.root/"python.exe"
        python.touch()
        rt.scan["pythons"] = [dict(path=str(python), is_64bit=True, major=3, minor=12)]
        with patch.object(rt, "_check_model"):
            for patch_ in ({"ben2":str(rt.root)}, {"device":"cpu", "proxy":""},
                           {"model":"ben2"}, {"python":str(python)}, None):
                with self.subTest(change=patch_):
                    self.release.reset_mock()
                    self.cache.reset_mock()
                    self.imagesr.reset_mock()
                    if patch_ is None:
                        rt._sync()
                    else:
                        rt.update(patch_)
                    self.release.assert_called_once_with()
                    self.cache.assert_called_once_with(all_=True)
                    reset_imagesr = patch_ is None or bool({"python","device"} & patch_.keys())
                    self.assertEqual(self.imagesr.call_count, int(reset_imagesr))
                    for reset in self.dlss:
                        self.assertEqual(reset.call_count, int(patch_ is None))
