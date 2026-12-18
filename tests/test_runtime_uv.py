"""用小型内存压缩包和模拟进程验证 uv 安装。所有写入都在独立临时目录。"""
import errno
import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from core.runtime import env_manager as env


def package(*names):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for name in names:
            archive.writestr(name, b"uv-binary")
    return payload.getvalue()


def response(payload, *, url="https://example.org/uv", headers=None):
    stream = io.BytesIO(payload)
    stream.headers = headers or {}
    stream.geturl = lambda: url
    return stream


def check(payload):
    return len(payload), hashlib.sha256(payload).hexdigest()


class UvSetup(unittest.TestCase):
    def setUp(self):
        # 与运行时探测返回的绝对路径一致，包括 Windows 临时目录的实际大小写。
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(
            env.config, create=True, RUNTIME_DIR=self.root, RUNTIME_UV_DIR=self.root / "uv",
            RUNTIME_SETTINGS_PATH=self.root / "settings.json",
        ))
        self.enterContext(patch.object(env.sys, "platform", "win32"))
        self.enterContext(patch.object(env, "_uv_probe_cache", {}))
        self.rt = env.RuntimeManager()
        self.target = self.rt.bundled_uv_path()
        self.wheel = package("uv-1.data/scripts/uv.exe", "../unused.txt", "uvw.exe")
        self.zip = package("uv.exe")
        self.enterContext(patch.multiple(env, _UV_WHEEL_CHECK=check(self.wheel), _UV_ZIP_CHECK=check(self.zip)))
        self.urlopen = self.enterContext(patch.object(env.urllib.request, "urlopen"))
        self.run = self.enterContext(patch.object(env, "_run"))
        self.ok = subprocess.CompletedProcess([], 0, f"uv {env._UV_VERSION} (test build)", "")
        self.run.return_value = self.ok
        self.events = []

    def install(self):
        return self.rt.install_uv(lambda *event: self.events.append(event))

    def test_nested_wheel_fresh_probes_despite_previous_miss(self):
        self.assertIsNone(env._probe_uv(self.target))
        self.urlopen.return_value = response(self.wheel)
        info = self.install()
        self.assertEqual((info.source, info.path), ("bundled", str(self.target)))
        self.assertEqual(self.rt.get_saved_uv_path(), info.path)
        self.assertEqual(self.target.read_bytes(), b"uv-binary")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        commands = [call.args[0] for call in self.run.call_args_list]
        self.assertEqual(Path(commands[0][0]).parent.parent, self.target.parent)
        self.assertEqual(commands[-1], [info.path, "--version"])
        self.assertEqual(len(commands), 2)
        self.assertEqual(self.events[-1][1], 100)

    def test_mirror_html_and_wrong_hash_fall_back_to_github_zip(self):
        self.rt.set_github_proxy("")
        self.urlopen.side_effect = [
            response(b"<html>", headers={"Content-Type": "text/html"}),
            response(self.wheel[:-1] + b"!"), TimeoutError(), response(self.zip),
        ]
        self.install()
        urls = [call.args[0].full_url for call in self.urlopen.call_args_list]
        self.assertIn("pypi.tuna.tsinghua.edu.cn", urls[0])
        self.assertIn("pypi.mirrors.ustc.edu.cn", urls[1])
        self.assertIn("files.pythonhosted.org", urls[2])
        self.assertEqual(urls[3], env._UV_ZIP)
        self.assertIn("HTML", str(self.events))
        self.assertIn("SHA-256 校验失败", str(self.events))
        self.assertEqual([e[1] for e in self.events], sorted(e[1] for e in self.events))

    def test_mirror_official_proxy_and_direct_all_reported_without_running_script(self):
        self.urlopen.side_effect = [
            response(self.wheel, url="http://example.org/uv"),
            response(self.wheel[:5]),
            TimeoutError("timeout token=hidden123"),
            OSError("connection error https://user:password123@private.invalid/path?token=hidden123"),
            response(b"html banner"),
        ]
        with self.assertRaises(RuntimeError) as caught:
            self.install()
        for part in ("非 HTTPS", "不完整", "ghproxy.net", "timeout", "github.com", "ZIP 文件头", str(self.target)):
            self.assertIn(part, str(caught.exception))
        self.assertNotIn("hidden123", str(caught.exception))
        self.assertNotIn("hidden123", str(self.events))
        self.assertNotIn("password123", str(caught.exception))
        self.assertNotIn("password123", str(self.events))
        self.assertEqual(list(self.target.parent.iterdir()), [])
        self.run.assert_not_called()

    def test_missing_ambiguous_or_unsafe_executable_refused(self):
        for names in (("uvx.exe",), ("uv.exe", "other/UV.exe"), ("../uv.exe",), ("X:\\uv.exe",)):
            with self.subTest(names=names):
                data = package(*names)
                self.urlopen.return_value = response(data)
                with patch.object(env, "_UV_WHEEL_CHECK", check(data)), self.assertRaisesRegex(RuntimeError, "解压"):
                    self.install()
                self.assertFalse(self.target.exists())
        self.run.assert_not_called()

    def test_probe_failure_keeps_original_and_does_not_download_again(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"previous")
        self.urlopen.return_value = response(self.wheel)
        self.run.return_value = subprocess.CompletedProcess([], 7, "", "failed to execute")
        with self.assertRaises(RuntimeError) as caught:
            self.install()
        for text in ("uv --version", "退出码 7", "failed to execute", str(self.target.parent)):
            self.assertIn(text, str(caught.exception))
        self.assertEqual(self.target.read_bytes(), b"previous")
        self.urlopen.assert_called_once()

    def test_locked_target_is_retried_locally_and_previous_exe_preserved(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"previous")
        self.urlopen.return_value = response(self.wheel)
        with patch.object(env.time, "sleep"), patch.object(env.os, "replace", side_effect=PermissionError("locked")) as move:
            with self.assertRaisesRegex(RuntimeError, "替换 uv.exe") as caught:
                self.install()
        self.assertIn(str(self.target), str(caught.exception))
        self.assertIn("locked", str(caught.exception))
        self.assertEqual(move.call_count, 3)
        self.assertEqual(self.target.read_bytes(), b"previous")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        self.urlopen.assert_called_once()

    def test_installed_probe_failure_never_passes_using_global_uv(self):
        self.urlopen.return_value = response(self.wheel)
        self.run.side_effect = [self.ok, subprocess.CompletedProcess([], 0, "wrong program", "")]
        with patch.object(env.shutil, "which") as which, self.assertRaisesRegex(RuntimeError, "版本输出异常"):
            self.install()
        self.assertFalse(self.rt.get_saved_uv_path())
        self.assertFalse(self.target.exists())
        which.assert_not_called()
        self.assertLess(self.events[-1][1], 100)

    def test_changed_source_prefers_selected_mirror_and_avoids_credentials(self):
        self.rt.set_pip_index_url("https://mirrors.aliyun.com/pypi/simple")
        self.urlopen.side_effect = [TimeoutError(), response(self.wheel)]
        self.install()
        urls = [call.args[0].full_url for call in self.urlopen.call_args_list]
        self.assertIn("mirrors.aliyun.com/pypi/packages/", urls[0])
        self.assertIn("pypi.tuna.tsinghua.edu.cn", urls[1])
        self.rt.set_pip_index_url("https://:secret@private.invalid/simple")
        self.urlopen.side_effect = [response(self.wheel)]
        self.install()
        self.assertNotIn("secret", str(self.urlopen.call_args_list))
        self.assertNotIn("secret", str(self.events))

    def test_settings_write_failure_restores_previous_file_and_choice(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"previous")
        self.rt.set_uv_path("old-path")
        self.urlopen.return_value = response(self.wheel)
        with patch.object(self.rt, "save_settings", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            with self.assertRaisesRegex(RuntimeError, "保存 uv 路径失败") as caught:
                self.install()
        self.assertIn(str(env.config.RUNTIME_SETTINGS_PATH), str(caught.exception))
        self.assertIn("访问被拒绝", str(caught.exception))
        self.assertEqual(self.rt.get_saved_uv_path(), "old-path")
        self.assertEqual(self.target.read_bytes(), b"previous")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        self.assertLess(self.events[-1][1], 100)

    def test_final_version_mismatch_does_not_replace_previous_installation(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"previous")
        self.urlopen.return_value = response(self.wheel)
        self.run.side_effect = [self.ok, subprocess.CompletedProcess([], 0, "uv 1.0.0", "")]
        with self.assertRaisesRegex(RuntimeError, "安装后的 uv 版本不符") as caught:
            self.install()
        self.assertIn(str(self.target), str(caught.exception))
        self.assertEqual(self.target.read_bytes(), b"previous")
        self.assertFalse(self.rt.get_saved_uv_path())

    def test_old_binary_preserved_if_rollback_target_becomes_locked(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"previous")
        self.urlopen.return_value = response(self.wheel)
        self.run.side_effect = [self.ok, subprocess.CompletedProcess([], 1, "", "execution blocked")]
        replace = env.os.replace

        def locked_after_install(source, target):
            if source.name == "previous.exe":
                raise PermissionError("sharing violation")
            replace(source, target)

        with patch.object(env.os, "replace", side_effect=locked_after_install):
            with self.assertRaisesRegex(RuntimeError, "旧文件已保留") as caught:
                self.install()
        backup, = self.target.parent.glob("*.bak")
        self.assertEqual(backup.read_bytes(), b"previous")
        self.assertIn(str(backup), str(caught.exception))
        self.assertFalse(self.rt.get_saved_uv_path())

    def test_unwritable_install_directory_fails_before_download(self):
        error = PermissionError(errno.EACCES, "Permission denied", str(self.target.parent))
        with patch.object(Path, "mkdir", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, "创建 uv 目录失败") as caught:
                self.install()
        for text in ("访问被拒绝", str(self.target.parent), "Errno 13"):
            self.assertIn(text, str(caught.exception))
        self.urlopen.assert_not_called()
        self.run.assert_not_called()

    def test_no_mirror_switch_when_disk_is_full(self):
        self.urlopen.return_value = response(self.wheel)
        with patch.object(env, "_extract_uv", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaisesRegex(RuntimeError, "解压 uv.exe 失败") as caught:
                self.install()
        for text in ("磁盘空间不足", str(self.target.parent), "Errno 28"):
            self.assertIn(text, str(caught.exception))
        self.urlopen.assert_called_once()
        self.run.assert_not_called()
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_manual_install_after_negative_probe_does_not_need_restart(self):
        self.assertIsNone(env._probe_uv(self.target))
        self.target.parent.mkdir()
        self.target.write_bytes(b"uv-binary")
        self.assertTrue(env._probe_uv(self.target).found)
        self.run.assert_called_once()
