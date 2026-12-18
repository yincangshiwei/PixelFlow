"""模型只下载到临时目录。使用内存响应验证断点、回滚、换源与完整性。"""
import hashlib
import io
import stat
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

from core.runtime.model_download import download_file
from engine.adapters.maintenance_storage import MaintenanceChange


def response(data, status=200, **headers):
    result = io.BytesIO(data)
    result.status = status
    result.headers = headers
    return result


class ModelDownload(unittest.TestCase):
    payload = b"abcdef"
    digest = hashlib.sha256(payload).hexdigest()
    sources = [("魔搭", "https://primary.invalid/x"), ("备选", "https://secondary.invalid/x")]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.dest = self.root / "models/matting/ben3/ben3.safetensors"
        self.cache = self.dest.parent.parent / ".ben3-parts"
        self.part = self.cache / (self.digest + ".part")
        self.notify = Mock()
        self.opener = Mock()
        self.enterContext(patch("core.runtime.model_download.time.sleep"))

    def download(self, *, sources=None, cache=None):
        download_file(self.dest, self.sources if sources is None else sources, len(self.payload),
                      self.digest, self.notify, opener=self.opener, part_dir=cache or self.cache)

    def test_interruption_and_rollback_keep_valid_weight_and_resume_next_job(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(b"existing")
        for model, action in [("ben3", "download"), ("ben3", "download_imagesr")]:
            with self.subTest(action=action):
                def start():
                    change = MaintenanceChange(self.root, dict(model=model, action=action, id=uuid4().hex))
                    change.prepare(lambda **_: None, lambda: False)
                    return change
                if action == "download_imagesr":
                    self.dest = self.root/"models/upscale/imagesr/vae/diffusion_pytorch_model.safetensors"
                    self.dest.parent.mkdir(parents=True)
                    self.dest.write_bytes(b"existing")
                    self.cache = self.root/"models/upscale/.imagesr-parts"
                    self.part = self.cache/(self.digest + ".part")
                first = start()
                self.opener.side_effect = [response(b"abc"), URLError("offline"), TimeoutError(), TimeoutError()]
                with self.assertRaisesRegex(ValueError, "连接超时"):
                    self.download()
                self.assertFalse(self.dest.exists())
                self.assertEqual(self.part.read_bytes(), b"abc")
                first.restore()
                self.assertEqual(self.dest.read_bytes(), b"existing")
                second = start()
                self.opener.side_effect = [response(b"def", 206, **{"Content-Range": "bytes 3-5/6"})]
                self.download()
                self.assertEqual(self.opener.call_args.args[0].get_header("Range"), "bytes=3-")
                self.assertEqual(self.dest.read_bytes(), self.payload)
                self.assertFalse(self.part.exists())
                self.notify.assert_any_call("从已下载的 50% 继续下载", 3)
                second.commit()

    def test_rechecks_local_or_complete_staged_file_without_network(self):
        self.cache.mkdir(parents=True)
        self.part.write_bytes(self.payload)
        self.download()
        self.assertFalse(self.part.exists())
        self.download()
        self.opener.assert_not_called()
        self.assertEqual(self.dest.read_bytes(), self.payload)

    def test_mirror_returning_html_or_bad_length_never_publishes_it(self):
        for bad in (response(b" <HTML>"), response(b"abcdef", **{"Content-Type":"text/html"}),
                    response(b"abcdef", **{"Content-Length":"7"}), response(b"too long")):
            with self.subTest(headers=bad.headers):
                self.opener.reset_mock()
                self.opener.side_effect = [bad, response(self.payload)]
                self.download()
                self.assertEqual([c.args[0].full_url for c in self.opener.call_args_list],
                                 [url for _, url in self.sources])
                self.assertEqual(self.dest.read_bytes(), self.payload)
                self.dest.unlink()

    def test_ignored_range_restarts_safely_and_other_digests_are_untouched(self):
        self.cache.mkdir(parents=True)
        other = self.cache / ("0"*64 + ".part")
        other.write_bytes(b"previous revision")
        self.part.write_bytes(b"abc")
        self.opener.side_effect = [response(self.payload)]
        self.download()
        self.assertEqual(self.opener.call_args.args[0].get_header("Range"), "bytes=3-")
        self.assertEqual(self.dest.read_bytes(), self.payload)
        self.assertEqual(other.read_bytes(), b"previous revision")

    def test_checksum_failure_keeps_existing_file(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(b"existing")
        self.opener.side_effect = [response(b"abcdef"[::-1])]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.download()
        self.assertEqual(self.dest.read_bytes(), b"existing")
        self.assertFalse(self.part.exists())
        self.opener.assert_called_once()

    def test_cancel_during_progress_and_disk_error_do_not_trigger_fallback(self):
        def cancel(message, received):
            if received:
                raise InterruptedError("取消")
        self.notify.side_effect = cancel
        self.opener.side_effect = [response(b"abc")]
        with self.assertRaisesRegex(InterruptedError, "取消"):
            self.download()
        self.opener.assert_called_once()
        self.assertEqual(self.part.read_bytes(), b"abc")
        self.notify.side_effect = None
        self.opener.reset_mock()
        self.opener.side_effect = [response(self.payload)]
        with patch.object(Path, "open", side_effect=PermissionError(13, "denied", str(self.part))):
            with self.assertRaisesRegex(PermissionError, "denied"):
                self.download()
        self.opener.assert_called_once()
        self.assertEqual(self.part.read_bytes(), b"abc")
        self.assertFalse(self.dest.exists())

    def test_http_errors_hide_query_and_credentials(self):
        self.opener.side_effect = [
            HTTPError("https://x.invalid/?token=secret", 403, "secret", {}, None),
            URLError("proxy https://user:password@example.invalid"),
        ] * 2
        with self.assertRaisesRegex(ValueError, "HTTP 403") as error:
            self.download()
        self.assertNotIn("password", str(error.exception))
        self.assertNotIn("secret", str(error.exception))
        for request in self.opener.call_args_list:
            self.assertFalse(request.args[0].has_header("Authorization"))

    def test_refuses_unsafe_download_sources_or_redirected_cache(self):
        for url in ("http://x.invalid/", "https://x.invalid/?token=x", "https://x:y@x.invalid/"):
            with self.assertRaisesRegex(ValueError, "公开 HTTPS"):
                self.download(sources=[("site",url)])
        with self.assertRaisesRegex(ValueError, "没有可用"):
            self.download(sources=[])
        with self.assertRaisesRegex(ValueError, "续传目录"):
            self.download(cache=self.root/"unrelated"/"cache")
        self.cache.mkdir(parents=True)
        self.part.write_bytes(b"untouched")
        # 无需在用户机器上具备建立硬链接的权限。
        lstat = Path.lstat
        def stat_link(path):
            return Mock(st_mode=stat.S_IFREG, st_nlink=2) if path == self.part else lstat(path)
        with patch.object(Path, "lstat", stat_link), self.assertRaisesRegex(ValueError, "链接"):
            self.download()
        self.opener.assert_not_called()
        self.assertEqual(self.part.read_bytes(), b"untouched")
