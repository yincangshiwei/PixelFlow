"""用短命的测试进程验证 Windows 抠图会话清理，不加载模型。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core.matting import inference


WORKER = """
import json, os, subprocess, sys, time
print(json.dumps(dict(ok=True, event="ready", worker_pid=os.getpid())), flush=True)
for line in sys.stdin:
    if json.loads(line)["cmd"] == "shutdown":
        sys.exit(0)
    leaf = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(8)"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(json.dumps(dict(ok=True, pids=[os.getpid(), leaf.pid])), flush=True)
time.sleep(8)  # 模拟引擎强退后仍在计算的 worker
"""


def start_worker(script):
    session = inference._PersistentMattingWorker("ben3", device="cpu", weights_dir=None, weights_file=None)
    with patch.object(inference, "_resolve_worker_script", return_value=script), \
            patch.dict(inference._verified_model_envs, ben3="test"):
        session._start(Path(sys.executable), "cpu", 5)
    return session


@unittest.skipUnless(os.name == "nt", "需要 Windows Job Object")
class MattingProcessTreeTest(unittest.TestCase):
    def setUp(self):
        self.script = Path(self.enterContext(tempfile.TemporaryDirectory())) / "worker.py"
        self.script.write_text(WORKER, encoding="utf-8")

    def track(self, pids):
        import _winapi
        handles = []
        for pid in pids:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
            self.addCleanup(_winapi.CloseHandle, handle)
            self.assertEqual(_winapi.WaitForSingleObject(handle, 0), _winapi.WAIT_TIMEOUT)
            handles.append(handle)
        return handles

    def assert_stopped(self, handles):
        import _winapi
        for handle in handles:
            self.assertEqual(_winapi.WaitForSingleObject(handle, 2000), _winapi.WAIT_OBJECT_0)

    def test_shutdown_is_graceful_and_reaps_descendants(self):
        session = start_worker(self.script)
        self.addCleanup(session.close)
        proc = session._proc
        handles = self.track(session._send_and_recv({"cmd": "ping"}, 5)["pids"])
        session.close()
        self.assertEqual(proc.returncode, 0)
        self.assert_stopped(handles)

    def test_abrupt_engine_exit_reaps_worker_and_descendants(self):
        code = """
import json, os, sys
sys.path.insert(0, "tests")
from test_matting_process_tree import start_worker
session = start_worker(sys.argv[1])
print(json.dumps(session._send_and_recv({"cmd": "ping"}, 5)["pids"]), flush=True)
sys.stdin.readline()
os._exit(0)
"""
        with subprocess.Popen([sys.executable, "-B", "-c", code, str(self.script)],
                              cwd=Path(__file__).resolve().parents[1], creationflags=subprocess.CREATE_NO_WINDOW,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as engine:
            handles = self.track(json.loads(engine.stdout.readline()))
            engine.stdin.close()
            self.assertEqual(engine.wait(timeout=5), 0)
            self.assert_stopped(handles)

    def test_job_denied_keeps_normal_worker_shutdown(self):
        with patch.object(inference, "managed_tree", side_effect=PermissionError("restricted")):
            session = start_worker(self.script)
        proc = session._proc
        session.close()
        self.assertEqual(proc.returncode, 0)
