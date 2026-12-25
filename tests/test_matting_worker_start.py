"""用临时模块运行真实抠图进程入口，不依赖模型、显卡和外部包。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from core.matting import inference
from core.runtime.env_manager import ModelEnvStatus


WORKERS = Path(__file__).resolve().parents[1] / "core/matting/workers"


class MattingWorkerStartTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for script in WORKERS.glob("*.py"):
            shutil.copyfile(script, self.root / script.name)
        (self.root / "model.safetensors").write_bytes(b"fixture")
        (self.root / "noisy.py").write_text(
            """print('{"ok":false,"event":"ready","error":"library message"}')""", encoding="utf8")
        (self.root / "torch.py").write_text("""
import os
class cuda:
    @staticmethod
    def is_available():
        assert os.environ.get("CUDA_VISIBLE_DEVICES") != "-1", "CPU 不应查询 CUDA"
        return True

class Tensor:
    def __add__(self, value): return self
    def sum(self): return self
    def item(self): return 4

def ones(size, device):
    if os.environ["TEST_BROKEN_CUDA"] == "1":
        raise RuntimeError("kernel launch failed")
    return Tensor()
""", encoding="utf8")
        (self.root / "ben3.py").write_text("""
import sys
from pathlib import Path
class BEN3:
    def __init__(self, path, device):
        import os
        assert "noisy" in sys.modules
        if device == "cpu":
            assert os.environ["CUDA_VISIBLE_DEVICES"] == "-1"
        assert Path(path).read_bytes() == b"fixture"
        Path(path).with_name("loaded").write_text(device)
""", encoding="utf8")

    def start(self, model="ben3", *, imports="torch,noisy", broken=False):
        # -E -S 屏蔽本机 PYTHONPATH 和 site-packages，只从临时脚本目录加载替身。
        result = subprocess.run(
            [sys.executable, "-E", "-S", "-B", "-X", "utf8", f"{model}_worker.py",
             "--serve", "--device", "auto", "--weights-file", "model.safetensors"],
            cwd=self.root, env={**os.environ, "PF_MATTING_IMPORTS": imports, "CUDA_VISIBLE_DEVICES": "0",
                                "TEST_BROKEN_CUDA": "1" if broken else "0"},
            input='{"cmd":"ping"}\n{"cmd":"shutdown"}\n', encoding="utf8", capture_output=True, timeout=10,
        )
        self.assertTrue(result.stdout, result.stderr)
        return result.returncode, [json.loads(line) for line in result.stdout.splitlines()]

    def test_dependency_output_cannot_impersonate_ready(self):
        code, packets = self.start()
        self.assertEqual(code, 0, packets)
        self.assertEqual([p["event"] for p in packets], ["ready", "pong", "bye"])
        self.assertTrue(all(p["ok"] for p in packets))
        self.assertEqual([p["device"] for p in packets[:2]], ["cuda", "cuda"])
        self.assertEqual((self.root / "loaded").read_text(), "cuda")

    def test_cuda_compute_failure_is_distinct_from_missing_dependencies(self):
        for model in ("ben3", "ben2", "rmbg2"):
            with self.subTest(model=model):
                code, (reply,) = self.start(model, broken=True)
                self.assertNotEqual(code, 0)
                self.assertEqual(reply["event"], "ready")
                self.assertFalse(reply["ok"])
                self.assertTrue(reply["cuda_probe_failed"])
                self.assertIn("kernel launch failed", reply["error"])
        self.assertFalse((self.root / "loaded").exists())

    def test_missing_dependency_reports_its_name(self):
        code, (reply,) = self.start(imports="torch,noisy,pf_missing_dependency")
        self.assertNotEqual(code, 0)
        self.assertEqual(reply["event"], "ready")
        self.assertFalse(reply["ok"])
        self.assertFalse(reply.get("cuda_probe_failed"))
        self.assertIn("pf_missing_dependency", reply["error"])
        self.assertFalse((self.root / "loaded").exists())

    def session(self, device):
        self.enterContext(patch.dict(os.environ, TEST_BROKEN_CUDA="1", CUDA_VISIBLE_DEVICES="0"))
        self.enterContext(patch.dict(inference._verified_model_envs, clear=True))
        self.enterContext(patch.object(inference, "_workers_dir", return_value=self.root))
        rt = self.enterContext(patch.object(inference, "get_runtime_manager")).return_value
        rt.model_python.return_value = Path(sys.executable)
        rt.get_model_env_status.return_value = ModelEnvStatus("ben3", "test", ready=True)
        rt.check_model_python.return_value = ModelEnvStatus("ben3", "test")
        rt.model_imports.return_value = ["torch", "noisy"]
        session = inference._PersistentMattingWorker(
            "ben3", device=device, weights_dir=None, weights_file=str(self.root / "model.safetensors"))
        self.addCleanup(session.close)
        return rt, session

    def test_auto_restarts_on_cpu_before_reading_weights_and_reuses_it(self):
        rt, session = self.session("auto")
        session.start(10)
        self.assertEqual(session._actual_device, "cpu")
        self.assertEqual((self.root / "loaded").read_text(), "cpu")
        self.assertEqual(os.environ["CUDA_VISIBLE_DEVICES"], "0")
        pid = session._proc.pid
        session.start(10)
        self.assertEqual(session._proc.pid, pid)
        rt.get_model_env_status.assert_called_once_with("ben3", quick=True)
        self.assertIn("ben3", inference._verified_model_envs)

    def test_timeout_samples_worker_before_shutdown_without_extending_deadline(self):
        from core.matting import trace
        _, session = self.session("cpu")
        (self.root / "ben3_worker.py").write_text("""
import json, os, sys, time
from pixelflow_device import stage
stage("load_model")
print(json.dumps(dict(event="ready", ok=True, device="cpu", worker_pid=os.getpid(),
                      runtime={"torch":"fixture+cpu", "threads":4, "private":"not-an-option"})), flush=True)
for line in sys.stdin:
    if json.loads(line)["cmd"] == "shutdown":
        break
    stage("ben3_read")
    stage("ben3_guided_fast", [(640, 480)])
    time.sleep(.55)
""", encoding="utf8")
        with self.assertLogs("engine.models", "INFO") as logs, \
                patch.object(trace, "_FIRST_SAMPLE", .05), patch.object(trace, "_SAMPLE_INTERVAL", .08), \
                trace.matting_context(smart=True, job_id="job123", original_px=[(920, 800)]):
            session.start(10)
            with self.assertRaises(inference.MattingTimeout):
                session.infer(self.root/"private-photo", self.root/"out", guide_path=self.root/"private-guide",
                              timeout=.4)
        records = [json.loads(r.getMessage().removeprefix("matting ")) for r in logs.records
                   if r.getMessage().startswith("matting ")]
        calls = [x for x in records if x["operation"] == "infer"]
        self.assertGreaterEqual(sum(x["status"] == "waiting" for x in calls), 2)
        self.assertEqual(len({x["trace_id"] for x in calls}), 1)
        end = calls[-1]
        self.assertEqual(end["status"], "timeout")
        self.assertEqual(end["job_id"], "job123")
        self.assertEqual(end["stage"], "ben3_guided_fast")
        self.assertEqual(end["input_px"], [[640, 480]])
        self.assertEqual(end["original_px"], [[920, 800]])
        self.assertEqual(end["guided"], [True])
        self.assertTrue(end["smart"])
        self.assertEqual(end["runtime"]["torch"], "fixture+cpu")
        self.assertEqual(end["pid"], session._worker_pid)
        self.assertIn("cpu_name", end["hardware"])
        self.assertIn("memory_total_mib", end["hardware"])
        self.assertIn("gpus", end["hardware"])
        self.assertIn("process_cpu_pct", end["resources"])
        self.assertIn("working_set_mib", end["resources"])
        self.assertNotIn("private-photo", str(records))
        self.assertNotIn("private-guide", str(records))
        self.assertNotIn("not-an-option", str(records))
        self.assertFalse(session.alive)

    def test_mixed_batch_records_choices_in_order_without_paths(self):
        from core.matting.trace import ModelTrace
        with self.assertLogs("engine.models", "INFO") as logs:
            trace = ModelTrace("ben3", None, "infer_batch", 600, "auto", "cpu", {}, guided=[False, True])
            trace.record("ok", reply={"items": [{"output": "private-path"}, {"native": 2, "chosen": 1}]})
        record = json.loads(logs.records[-1].getMessage().removeprefix("matting "))
        self.assertEqual(record["candidates"], [None, {"native": 2, "chosen": 1}])
        self.assertNotIn("private-path", str(record))

    def test_oneshot_fallback_includes_hardware_on_timeout(self):
        self.session("cpu")
        with self.assertLogs("engine.models", "INFO") as logs, \
                patch.object(inference.subprocess, "run", side_effect=subprocess.TimeoutExpired("fixture", 600)), \
                self.assertRaisesRegex(inference.MattingTimeout, ">600s"):
            inference._run_worker_oneshot(
                "ben3", self.root/"private-photo", self.root/"out", device="cpu", refine=False,
                weights_dir=None, weights_file=None, guide_path=self.root/"private-guide")
        record = json.loads(logs.records[-1].getMessage().removeprefix("matting "))
        self.assertEqual((record["operation"], record["status"]), ("oneshot", "timeout"))
        self.assertEqual(record["guided"], [True])
        self.assertIn("cpu_name", record["hardware"])
        self.assertNotIn("private-", str(record))

    def test_telemetry_failure_does_not_change_real_worker_start(self):
        from core.matting import trace
        _, session = self.session("cpu")
        with self.assertLogs("engine.models", "INFO") as logs, \
                patch.object(trace, "_hardware", side_effect=OSError("blocked")), \
                patch("core.matting.telemetry.ProcessSampler", side_effect=PermissionError("access denied")):
            session.start(10)
        self.assertTrue(session.alive)
        self.assertEqual(session._actual_device, "cpu")
        self.assertIn('"status":"ready"', "\n".join(logs.output))

    def test_forced_cuda_never_retries_cpu_or_caches_failed_start(self):
        rt, session = self.session("cuda")
        with self.assertLogs("engine.models", "DEBUG") as logs, \
                self.assertRaisesRegex(inference.MattingError, "kernel launch failed"):
            session.start(10)
        for detail in ("model=ben3", "stage=start", "device=cuda", "Traceback", "kernel launch failed"):
            self.assertIn(detail, "\n".join(logs.output))
        self.assertFalse(session.alive)
        self.assertFalse((self.root / "loaded").exists())
        self.assertNotIn("ben3", inference._verified_model_envs)
        rt.get_model_env_status.assert_called_once_with("ben3", quick=True)

    def test_stale_metadata_triggers_full_diagnostic_only_on_import_failure(self):
        rt, session = self.session("cpu")
        rt.model_imports.return_value.append("pf_missing_dependency")
        rt.get_model_env_status.side_effect = [
            ModelEnvStatus("ben3", "test", ready=True), ModelEnvStatus("ben3", "test", detail="修复依赖"),
        ]
        with self.assertRaisesRegex(inference.MattingError, "修复依赖"):
            session.start(10)
        self.assertNotIn("ben3", inference._verified_model_envs)
        rt.invalidate_caches.assert_called_once_with(env="ben3")
        rt.get_model_env_status.assert_called_with("ben3", force=True)
