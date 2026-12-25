"""诊断文本不影响实际命令与路径。覆盖 Windows 和第三方工具常见故障。"""
import io
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.diagnostics import describe_error, model_failure, safe_text, stderr_lines
from engine.adapters.diagnostics import SafeFormatter, configure_diagnostics


class DiagnosticsTests(unittest.TestCase):
    def test_hints_include_raw_code_without_repetition(self):
        for raw, expected in (
            ("[WinError 32] sharing violation","文件正在被占用"),
            ("[WinError 33]","文件正在被占用"),
            ("[WinError 5] 文件可能被占用", "读写权限"),
            ("[Errno 13] Permission denied", "读写权限"),
            ("[WinError 112]","磁盘空间不足"),
            ("[WinError 206]","路径过长"),
            ("[WinError 3]", "文件或目录不存在"),
            ("Failed to extract archive\ncause: operation timed out", "网络等待超时"),
            ("os error 5" if os.name=="nt" else "os error 13", "读写权限"),
        ):
            with self.subTest(raw=raw):
                detail = describe_error(raw, path="runtime/uv", action="写入 uv 失败")
                self.assertIn(raw,detail)
                self.assertIn("runtime/uv",detail)
                self.assertIn(expected,detail)
                self.assertEqual(describe_error(detail),detail)
        self.assertNotIn("读写权限",describe_error("HTTP 403 Forbidden"))

    def test_stderr_and_formatter_hide_credentials_and_keep_action(self):
        raw = ("https://me:p@ss@host.example/file?X-Amz-Signature=PRIVATE&token=PRIVATE&size=33\n"
               "Authorization: Bearer PRIVATE\nCookie: a=PRIVATE; b=PRIVATE\n"
               "https://cn.example/item?auth_key=PRIVATE&OSSAccessKeyId=PRIVATE\n"
               "GITHUB_TOKEN=PRIVATE\n[WinError 32] file busy")
        exc = subprocess.CalledProcessError(1,["uv","https://me:PRIVATE@host.example"],stderr=raw.encode())
        detail = describe_error(exc, path="runtime/uv", action="更新 uv 失败")
        record = logging.LogRecord("test",logging.WARNING,"",0,raw,(),None)
        for result in (detail, SafeFormatter().format(record)):
            self.assertNotIn("PRIVATE",result)
            self.assertNotIn("me:p",result)
            self.assertIn("host.example",result)
            self.assertIn("WinError 32",result)
            self.assertIn("size=33",result)
        self.assertIn("文件正在被占用",detail)
        self.assertIn("更新 uv 失败",detail)
        self.assertEqual(detail, safe_text(detail))

    def test_nested_io_error_and_bounded_messages(self):
        try:
            raise PermissionError(13,"拒绝访问","source",5,"target")
        except PermissionError as exc:
            try:
                raise ValueError("写入失败") from exc
            except ValueError as wrapper:
                reason = describe_error(wrapper)
        for text in ("写入失败","WinError 5" if os.name=="nt" else "Errno 13","读写权限","source","target"):
            self.assertIn(text,reason)
        raw = "首行\n"+"x"*1000+"\n最后一行"
        text = safe_text(raw,96)
        self.assertEqual(len(text),96)
        self.assertTrue(text.startswith("首行") and text.endswith("最后一行"))

    def test_quoted_secrets_inline_images_and_long_prefixes(self):
        text = ('{"password":"hello WORLD", "api_key":"hello \\"more\\" WORLD", "size":42}\n'
                "token='hello WORLD'  next=ok\nsecret='hello \\'more\\' WORLD'\n"
                "data:image/png;base64,PRIVATE==\n"
                + "a"*100000 + " https://user:PRIVATE@example.com")
        result = safe_text(text, None)
        for secret in ("WORLD", "hello", "more", "PRIVATE"):
            self.assertNotIn(secret, result)
        for expected in ('"password":"***"', '"size":42', "token='***'", "next=ok", "***@example.com"):
            self.assertIn(expected, result)
        self.assertEqual(safe_text(result, None), result)

    def test_long_stderr_lines_are_discarded_without_losing_next_message(self):
        stream = io.BytesIO(b"token=" + b"x" * 25000 + b"PRIVATE\nnext line\n")
        lines = list(stderr_lines(stream))
        self.assertEqual(len(lines), 2)
        self.assertNotIn("PRIVATE", "".join(lines))
        self.assertEqual(lines[-1], "next line")


class DiagnosticFileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.root / "logs"
        for name in ("", "engine", "engine.models"):
            logger = logging.getLogger(name)
            self.enterContext(patch.object(logger, "handlers", []))
            self.enterContext(patch.object(logger, "propagate", True))
            self.addCleanup(logger.setLevel, logger.level)
            self.addCleanup(self.close_handlers, logger)

    @staticmethod
    def close_handlers(logger):
        for handler in logger.handlers:
            handler.close()

    def test_request_context_traceback_and_cancellation(self):
        from engine.interfaces.service import Engine
        configure_diagnostics(self.root)
        engine = Engine(self.root, lambda message: None)
        self.addCleanup(engine.close)
        params = dict(entry_id="im-3", job_id="jb-8", feature_id="resize", session_id="s-4",
                      output_version="PRIVATE", artifact="main", viewport={"max_size": 512})
        request = dict(protocol_version=1, method="result.open", params=params)
        for code, error in (("cancelled", InterruptedError("cancel")),
                            ("io_error", OSError("disk token='hello WORLD'")),
                            ("invalid_request", ValueError("invalid")),
                            ("internal_error", RuntimeError("failed"))):
            with patch.object(engine, "_dispatch", side_effect=error):
                reply = engine.handle({**request, "request_id": "req-" + code})
                self.assertEqual(reply["error"]["code"], code)
        trace = (self.logs / "debug.log").read_text(encoding="utf-8")
        for expected in ("method=result.open", "entry_id=im-3", "job_id=jb-8", "session_id=s-4",
                         "feature_id=resize", "request_id=req-io_error", "request_id=req-invalid_request",
                         "request_id=req-internal_error", "Traceback", "OSError: disk", "ValueError: invalid"):
            self.assertIn(expected, trace)
        for private in ("PRIVATE", "hello WORLD", "req-cancelled", "output_version"):
            self.assertNotIn(private, trace)
        summary = (self.logs / "app.log").read_text(encoding="utf-8")
        self.assertIn("request_id=req-internal_error", summary)
        self.assertNotIn("req-io_error", summary)

    def test_maintenance_uses_its_own_files(self):
        from engine.adapters import maintenance
        configure_diagnostics(self.root, maintenance=True)
        logging.warning("maintenance warning")
        with patch.object(maintenance, "get_runtime_manager", side_effect=OSError("test failure")), \
                self.assertRaises(SystemExit):
            maintenance.run_task("diagnose", "ben3", io.BytesIO())
        model_failure("ben3", "maintenance", "model error")
        self.assertEqual({p.name for p in self.logs.iterdir()}, {"maintenance-trace.log", "maintenance-debug.log"})
        text = (self.logs / "maintenance-trace.log").read_text(encoding="utf-8")
        for detail in ("action=diagnose", "model=ben3", "Traceback", "test failure", "model error"):
            self.assertIn(detail, text)

    def test_bad_directory_and_linked_log_do_not_leak_or_block_other_handlers(self):
        self.logs.write_text("occupied", encoding="utf-8")
        configure_diagnostics(self.root)
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            logging.warning("password=PRIVATE")
            self.assertEqual(self.logs.read_text(encoding="utf-8"), "occupied")
            original = self.root / "original"
            self.logs.rename(original)
            self.logs.mkdir()
            target = self.logs / "models.log"
            try:
                os.link(original, target)
            except PermissionError:
                # Windows 受限账号无法创建硬链接，模拟同一个 NTFS 文件有两个名称。
                target.write_text("occupied", encoding="utf-8")
                info = Mock(st_mode=original.stat().st_mode, st_nlink=2)
                with patch.object(Path, "lstat", return_value=info):
                    model_failure("ImageSR", "infer", "failed")
            else:
                model_failure("ImageSR", "infer", "failed")
            self.assertEqual(target.read_text(encoding="utf-8"), "occupied")
            logging.warning("recovered")
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(original.read_text(encoding="utf-8"), "occupied")
        self.assertIn("recovered", (self.logs / "app.log").read_text(encoding="utf-8"))

    def test_model_rotation_keeps_two_backups(self):
        configure_diagnostics(self.root)
        handler, = logging.getLogger("engine.models").handlers
        self.assertEqual(handler.maxBytes, 4 * 1024 * 1024)
        handler.maxBytes = 256
        for index in range(6):
            model_failure("ben3", "infer", f"failure-{index}", stderr="x"*180)
        self.assertEqual({p.name for p in self.logs.iterdir()}, {"models.log", "models.log.1", "models.log.2"})
        self.assertIn("failure-3", (self.logs / "models.log.2").read_text(encoding="utf-8"))

    def test_imagesr_drains_full_pipe_and_logs_only_failure_tail(self):
        from core.upscale import imagesr
        configure_diagnostics(self.root)
        self.addCleanup(imagesr.shutdown)
        worker = """
import sys
sys.stdin.readline()
print("first PRIVATE", file=sys.stderr)
for i in range(2048):
    print("diagnostic" * 12, file=sys.stderr)
print("failure token='hello WORLD'", file=sys.stderr)
raise SystemExit(13)
"""
        spawn = subprocess.Popen

        def run_fixture(command, **kwargs):
            return spawn([sys.executable, "-B", "-X", "utf8", "-c", worker], **kwargs)

        with patch.object(imagesr.subprocess, "Popen", side_effect=run_fixture), \
                patch.object(imagesr, "_timeout", return_value=5), self.assertRaisesRegex(RuntimeError, "意外退出"):
            imagesr._infer(sys.executable, "weights", {"device": "cpu"}, {"size": [2, 2], "source": "PRIVATE"},
                           lambda: False)
        text = (self.logs / "models.log").read_text(encoding="utf-8")
        for value in ("model=ImageSR", "stage=infer", "device=cpu", "exit=13", "failure token='***'"):
            self.assertIn(value, text)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("WORLD", text)
        self.assertFalse((self.logs / "debug.log").exists())

    def test_dlss_setup_failure_retains_native_stderr_and_exit_code(self):
        from core.upscale import dlss5_session as dlss
        configure_diagnostics(self.root)
        session = dlss.DLSS5Session(worker_path=Path(sys.executable), host_dir=self.root, reshade_log=None,
                                    input_width=64, input_height=64, output_width=128, output_height=128,
                                    frame_count=1, settings=dlss.NativeSettings())
        child = Mock(pid=100, stdin=io.BytesIO(), stdout=io.BytesIO(),
                     stderr=io.BytesIO(b"NGX 0x01 Authorization: Bearer PRIVATE\n"))
        child.wait.return_value = child.poll.return_value = 23
        with patch.object(dlss.subprocess, "Popen", return_value=child), self.assertRaises(dlss.DLSS5Error):
            session.start()
        text = (self.logs / "models.log").read_text(encoding="utf-8")
        for value in ("model=DLSS5", "stage=start", "exit=23", "NGX 0x01"):
            self.assertIn(value, text)
        self.assertNotIn("PRIVATE", text)
