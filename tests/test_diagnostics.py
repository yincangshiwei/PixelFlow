"""诊断文本不影响实际命令与路径。覆盖 Windows 和第三方工具常见故障。"""
import logging
import os
import subprocess
import unittest

from core.diagnostics import describe_error, safe_text
from engine.adapters.diagnostics import SafeFormatter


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
