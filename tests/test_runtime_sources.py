"""离线复现国内源正常、镜像缺包、原站回退和本机错误等情况。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from core.runtime import sources
from core.upscale import bundle_installer as bundle


def result(error=""):
    return subprocess.CompletedProcess([], int(bool(error)), "", error)


class PackageSources(unittest.TestCase):
    def setUp(self):
        self.run = Mock(return_value=result())
        self.report = Mock()

    def install(self, index=sources.TUNA, **kwargs):
        return sources.install_dependencies(
            self.run, ["uv", "pip", "install", "--python", "local"], cwd="target",
            index_args=["-i",index] if index else [], packages=["torch==2.13.0+cu126", "ben"],
            progress=self.report, model="ben3", **kwargs)

    def test_public_index_missing_package_then_timeout_and_fallback(self):
        self.run.side_effect = [result("No matching distribution"),result("timed out token=secret123"),result()]
        self.assertEqual(self.install().returncode,0)
        calls = [c.args[0] for c in self.run.call_args_list]
        self.assertEqual([c[c.index("-i")+1] for c in calls],[sources.TUNA,sources.ALIYUN,sources.PYPI])
        self.assertTrue(all(c.count("-i")==1 and "torch==2.13.0+cu126" in c for c in calls))
        self.assertNotIn("secret123",str(self.report.call_args_list))

    def test_private_and_explicit_sources_do_not_leak_package_selection(self):
        for index in ["", "https://private.example/simple", sources.PYPI]:
            self.run.reset_mock()
            self.run.return_value=result("HTTP 403")
            self.assertTrue(self.install(index).returncode)
            self.run.assert_called_once()

    def test_disk_hash_and_conflict_fail_without_retries(self):
        for reason in ["write failed: disk full", "Access is denied (os error 5)", "hash mismatch",
                       "networkx==3 and networkx==1 are incompatible"]:
            self.run.reset_mock()
            self.run.return_value=result(reason)
            self.assertTrue(self.install().returncode)
            self.run.assert_called_once()

    def test_git_outage_changes_git_only(self):
        self.run.side_effect = [result("git fetch failed: unable to access 'https://example.invalid'"),result()]
        self.install(git_env={"GIT_CONFIG_COUNT":"1"},git_fallbacks=[
            ("GitHub 原站",["torch==2.13.0+cu126","git+https://github.com/org/repo.git"],{})])
        a,b = self.run.call_args_list
        self.assertIn(sources.TUNA,b.args[0])
        self.assertIn("GIT_CONFIG_COUNT",a.kwargs["env"])
        self.assertNotIn("GIT_CONFIG_COUNT",b.kwargs["env"])
        self.assertEqual(b.kwargs["env"]["GIT_TERMINAL_PROMPT"],"0")

    def create(self, spec="3.12"):
        return sources.create_venv(self.run,["uv","venv","--python",spec,"target"],
            cwd="workspace",timeout=300,progress=self.report,model="ben3")

    def test_managed_python_network_error_inside_extraction(self):
        with patch.dict(os.environ, {}, clear=True):
            self.run.side_effect=[result("Failed to extract archive\ncause: operation timed out"), result()]
            self.assertFalse(self.create().returncode)
            first,second=self.run.call_args_list
            self.assertEqual(first.args,second.args)
            self.assertEqual(first.kwargs["env"]["UV_PYTHON_INSTALL_MIRROR"],sources.PYTHON_MIRROR)
            self.assertNotIn("env",second.kwargs)
            self.assertNotIn("UV_PYTHON_INSTALL_MIRROR",os.environ)

    def test_local_interpreter_and_configured_python_mirror_are_preserved(self):
        self.create("runtime/python/python.exe")
        with patch.dict(os.environ, {"UV_PYTHON_INSTALL_MIRROR":"https://internal.example"}):
            self.create()
        self.assertTrue(all("env" not in c.kwargs for c in self.run.call_args_list))

    def test_cleanup_reports_leaf_and_error_code(self):
        from core.runtime import env_manager
        with tempfile.TemporaryDirectory() as folder:
            error = PermissionError(13,"Permission denied",str(Path(folder)/"locked.dll"))
            with patch.object(env_manager.shutil, "rmtree", side_effect=error):
                with self.assertRaisesRegex(RuntimeError,"拒绝") as result:
                    env_manager._rmtree_retry(Path(folder),attempts=1)
                self.assertIn("locked.dll", str(result.exception))
                self.assertIn("Errno 13", str(result.exception))


class DLSSSources(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.urls = ["https://mirror.example/archive.zip", "https://github.com/owner/repo/archive.zip"]
        self.enterContext(patch.object(bundle, "_candidate_urls",return_value=self.urls))
        self.enterContext(patch.object(bundle, "find_release_asset",return_value=bundle.ReleaseAsset("runtime.zip","test")))
        self.download=self.enterContext(patch.object(bundle,"_download_to"))
        self.enterContext(patch.object(bundle, "inspect_bundle"))

    def test_html_or_incomplete_zip_does_not_stop_fallback(self):
        def get(url, dest, progress):
            if url == self.urls[0]:
                dest.write_bytes(b"<html>login</html>")
            else:
                with zipfile.ZipFile(dest,"w") as z:
                    for path,_,_ in bundle.REQUIRED_FILES:
                        z.writestr(path,b"fixture")
        self.download.side_effect=get
        bundle.install_bundle(dest_root=self.root)
        self.assertEqual(self.download.call_count,2)
        self.assertTrue((self.root/"host/nvngx.dll").is_file())

    def test_write_denied_does_not_trigger_second_download(self):
        self.download.side_effect=PermissionError(13,"Access denied",str(self.root/"runtime.zip"))
        with self.assertRaisesRegex(bundle.BundleInstallError,"拒绝") as error:
            bundle.install_bundle(dest_root=self.root)
        self.assertIn("runtime.zip", str(error.exception))
        self.download.assert_called_once()

    def test_cancel_stops_retry(self):
        self.download.side_effect=InterruptedError("取消")
        with self.assertRaises(InterruptedError):
            bundle.install_bundle(dest_root=self.root)
        self.download.assert_called_once()
