"""只在临时目录保存设置。用模拟的常驻模型检查何时需要释放。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine.adapters.runtime import Runtime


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
        stub("core.upscale.imagesr.shutdown")
        stub("core.upscale.dlss5.shutdown_upscale_sessions")
        stub("core.upscale.upscale_settings.reset_cache")
        stub("core.upscale.hardware_gate.clear_cache")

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
                    if patch_ is None:
                        rt._sync()
                    else:
                        rt.update(patch_)
                    self.release.assert_called_once_with()
                    self.cache.assert_called_once_with(all_=True)
