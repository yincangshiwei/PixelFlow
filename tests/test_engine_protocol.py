"""协议、错误恢复与无界面依赖。"""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from engine.interfaces.protocol import MAX_BYTES, encode
from engine.interfaces.stdio import serve

ROOT = Path(__file__).resolve().parents[1]


class ProtocolTests(unittest.TestCase):
    def exchange(self, requests):
        sink = io.BytesIO()
        with tempfile.TemporaryDirectory() as folder:
            serve(io.BytesIO(b"".join(requests)), sink, Path(folder))
        return [json.loads(line) for line in sink.getvalue().splitlines()]

    def test_invalid_frames_and_next_valid_request(self):
        hello = {"protocol_version": 1, "request_id": "中文", "method": "hello", "params": {}}
        replies = self.exchange([
            b"\xff\n", b"[1, 2]\n", b'{"x":1,"x":3}\n', b'{"y":NaN}\n',
            b"x" * (MAX_BYTES + 10) + b"\n", encode({**hello, "protocol_version": True}),
            encode({**hello, "method": "shell"}), encode({**hello, "params": {"cmd": "test"}}),
            encode(hello),
        ])
        self.assertEqual(len(replies), 9)
        for reply in replies[:-1]:
            self.assertIn("error", reply)
        self.assertEqual(replies[-1], {"protocol_version": 1, "request_id": "中文",
                                      "result": {"protocol_version": 1, "max_bytes": MAX_BYTES}})

    def test_engine_does_not_import_qt(self):
        code = """
import sys
from engine.interfaces.service import Engine
from engine.adapters.catalog import describe_features
assert len(describe_features()) == 6
assert not any(name.startswith(('PySide', 'PyQt', 'ui.')) for name in sys.modules)
"""
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, timeout=25)
