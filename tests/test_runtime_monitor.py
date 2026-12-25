"""模型状态与资源监视。使用模拟进程，不下载权重也不依赖显卡。"""
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.matting import inference
from engine.adapters import runtime_monitor
from engine.adapters.runtime import Runtime
from test_engine_features import LocalCase


class MonitorCase(LocalCase):
    def test_visibility_includes_cached_hardware_even_when_initially_hidden(self):
        with patch.object(runtime_monitor, "hardware_info", wraps=runtime_monitor.hardware_info) as probe, \
             patch.object(inference, "ensure_matting_session_ready") as ensure, \
             patch.object(runtime_monitor, "_Nvidia") as driver, \
             patch("subprocess.Popen") as spawn:
            driver.return_value.read.return_value = None
            probe.assert_not_called()
            info = self.call("runtime.visibility", hidden=True)["hardware"]
            self.assertEqual(set(info), {"os_name", "os_version", "cpu_name", "cpu_physical_cores",
                                         "cpu_logical_cores", "memory_total_mib", "gpus"})
            self.assertEqual(self.call("runtime.visibility", hidden=False)["hardware"], info)
            self.assertNotIn("hardware", self.call("runtime.monitor"))
            self.engine.monitor.close()
            probe.assert_called_once_with()
            ensure.assert_not_called()
            spawn.assert_not_called()

    def test_failed_hardware_read_does_not_discard_the_resident_session(self):
        session = {"model": "ben3", "device": "cpu"}
        with patch.object(runtime_monitor, "hardware_info", side_effect=OSError("private")) as probe, \
             patch.object(inference, "resident_matting_model", return_value=(session, runtime_monitor.time.monotonic())):
            for hidden in (True, False):
                self.assertEqual(self.call("runtime.visibility", hidden=hidden),
                                 {"hardware": None, "session": session})
            probe.assert_called_once_with()

    def test_idle_preference_keeps_session_and_plan(self):
        plan = self.plan("transparent_image", {})
        self.assertEqual(self.call("runtime.get")["settings"]["mattingIdle"], "10")
        with patch.object(self.engine.runtime, "_sync") as sync:
            for mode in ("off", "30", "hidden", "10"):
                state = self.call("runtime.update", patch={"mattingIdle": mode})
                self.assertEqual(state["settings"]["mattingIdle"], mode)
                self.assertEqual(Runtime(self.data).settings["mattingIdle"], mode)
            self.call("runtime.update", patch={"mattingIdle": "always"}, error=True)
            sync.assert_not_called()
        self.assertEqual(self.engine._plan.plan_id, plan["plan_id"])

    def test_rejected_runtime_change_preserves_previous_plan(self):
        plan = self.plan("transparent_image", {})
        self.engine.workflows.prepared = previous = object()
        locked, release = threading.Event(), threading.Event()

        def preview():
            with self.engine.previews.lock:
                locked.set()
                release.wait(5)

        thread = threading.Thread(target=preview)
        thread.start()
        try:
            self.assertTrue(locked.wait(3))
            error = self.call("runtime.update", patch={"model": "ben2"}, error=True)
            self.assertIn("预览仍在计算", error["message"])
        finally:
            release.set()
            thread.join(5)
        self.assertIs(self.engine.workflows.prepared, previous)
        self.assertEqual(self.run_plan(plan)[-1]["payload"]["status"], "completed")

    def test_load_without_images_failure_retry_and_release(self):
        self.call("import.clear")
        worker = SimpleNamespace(model_id="ben3", _actual_device="cpu", alive=True, last_used=10, close=Mock())
        with patch.object(self.engine.runtime, "require_model"), \
             patch.object(runtime_monitor, "prepare_matting_device"), \
             patch.object(inference, "_sessions", {}), \
             patch.object(inference, "ensure_matting_session_ready") as ensure:
            ensure.side_effect = inference.MattingError("权重不可读")
            result = self.call("runtime.matting", action="load", model="ben3")
            self.assertIsNone(result["session"])
            self.assertIn("权重不可读", result["error"])
            ensure.side_effect = lambda *a, **k: inference._sessions.update(fake=worker)
            result = self.call("runtime.matting", action="load", model="ben3")
            self.assertEqual(result, {"session": {"model":"ben3", "device":"cpu"}, "error":""})
            self.assertEqual(self.call("runtime.matting", action="release", model="ben3"),
                             {"session":None, "error":""})
            worker.close.assert_called_once()
            self.call("runtime.matting", action="load", model="invalid", error=True)

    def test_model_not_reported_until_ready_or_after_process_exit(self):
        worker = SimpleNamespace(model_id="ben2", _actual_device="cuda", alive=True, last_used=0)
        with patch.object(inference, "_sessions", {"model":worker}):
            self.assertIsNone(inference.resident_matting_model()[0])
            worker.last_used = 33
            self.assertEqual(inference.resident_matting_model(), ({"model":"ben2","device":"cuda"},33))
            worker.alive = False
            self.assertIsNone(inference.resident_matting_model()[0])

    def test_release_requires_idle_compute_and_respects_user_preference(self):
        monitor = self.engine.monitor
        with patch.object(inference, "resident_matting_model", return_value=({"model":"ben2"}, 100)), \
             patch.object(inference, "shutdown_matting_workers") as close, \
             patch.object(runtime_monitor.time, "monotonic", return_value=699) as clock:
            monitor._release_if_idle()
            close.assert_not_called()
            clock.return_value = 700
            monitor._release_if_idle()
            close.assert_called_once()
            close.reset_mock()
            for policy in ("30","off","hidden"):
                monitor.runtime.settings["mattingIdle"] = policy
                monitor._release_if_idle()
                close.assert_not_called()
            monitor._hidden = True
            with patch.object(monitor, "busy", return_value=True):
                monitor._release_if_idle()
                close.assert_not_called()
            with patch.object(monitor, "compute") as compute:
                compute.acquire.return_value = False
                monitor._release_if_idle()
                close.assert_not_called()
            monitor._release_if_idle()
            close.assert_called_once()

    def test_monitor_does_not_require_gpu_or_start_workers(self):
        self.assertEqual(runtime_monitor._cpu((42,100), (57,120)), 25)
        self.assertIsNone(runtime_monitor._cpu(None, (0,0)))
        self.assertIsNone(runtime_monitor._cpu((3,10), (3,10)))
        self.assertEqual(runtime_monitor._usage(8192, 2048), {"total":8192, "used":6144})
        self.assertIsNone(runtime_monitor._usage(0, 0))
        with patch.object(runtime_monitor, "_Nvidia") as driver, \
             patch.object(inference, "ensure_matting_session_ready") as ensure, \
             patch.object(runtime_monitor, "_times", return_value=None):
            self.assertIsNone(self.call("runtime.visibility", hidden=True)["session"])
            result = self.call("runtime.monitor")
            self.assertIsNone(result["cpu"])
            self.assertIsNone(result["gpu"])
            driver.assert_not_called()
            self.call("runtime.visibility", hidden=False)
            seen = threading.Event()
            driver.return_value.read.side_effect = lambda: seen.set()
            self.call("runtime.monitor")
            self.assertTrue(seen.wait(2))
            self.call("runtime.monitor")
            self.engine.monitor.close()
            driver.assert_called_once()
            driver.return_value.close.assert_called_once()
            ensure.assert_not_called()
