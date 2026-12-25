"""资源诊断只读系统计数，模拟不同显卡、权限不足和模型进程退出。"""
from contextlib import nullcontext
import ctypes
import json
import os
import struct
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.matting import telemetry


class MattingTelemetryTests(unittest.TestCase):
    def test_windows_core_topology_counts_threads_not_pairs(self):
        def core(mask, group=0, extra=0):
            affinity = struct.pack("<QH6x" if ctypes.sizeof(ctypes.c_size_t) == 8 else "<IH6x", mask, group)
            return struct.pack("<II22xH", 0, 32 + len(affinity) + extra, 1) + affinity + bytes(extra)

        # 同一处理器包含单双线程核心，第二组的线程掩码从最低位重新开始。
        data = core(0b11, extra=8) + core(0b100) + core(0b1, 1)
        self.assertEqual(telemetry._core_counts(data), (3, 4))
        self.assertEqual(telemetry._core_counts(core(1) + core(2)), (2, 2))
        for bad in (data[:-1], core(0), bytes(48), core(1) + bytes(1)):
            with self.assertRaises((ValueError, struct.error)):
                telemetry._core_counts(bad)

    def test_interval_cpu_and_memory_units(self):
        mib = 2**20
        proc = telemetry._Process(10, 1.25, 2 * mib, 3 * mib, mib, 45)
        self.enterContext(patch.object(telemetry.os, "cpu_count", return_value=8))
        self.enterContext(patch.object(telemetry.time, "monotonic", side_effect=[3, 5]))
        self.enterContext(patch.object(telemetry, "_memory", return_value=(16 * mib, 4 * mib)))
        self.enterContext(patch.object(telemetry, "_system_times", side_effect=[(10, 100), (14, 116)]))
        self.enterContext(patch.object(telemetry, "_process", side_effect=[proc, proc._replace(cpu_s=5.25)]))
        sampler = telemetry.ProcessSampler(10)
        first, second = sampler.sample(), sampler.sample()
        for key in ("system_cpu_pct", "process_cpu_pct", "process_cpu_cores", "interval_s"):
            self.assertIsNone(first[key])
        self.assertEqual(first["process_cpu_s"], 1.25)
        self.assertEqual(second, {
            "interval_s": 2, "system_cpu_pct": 75,
            "memory_total_mib": 16, "memory_available_mib": 4, "memory_used_mib": 12, "memory_used_pct": 75,
            "process_cpu_s": 5.25, "process_cpu_pct": 25, "process_cpu_cores": 2,
            "working_set_mib": 2, "peak_working_set_mib": 3, "private_mib": 1, "page_faults": 45,
        })

    def test_missing_readings_and_pid_reuse_do_not_report_another_process(self):
        proc = telemetry._Process(100, 5)
        self.enterContext(patch.object(telemetry.time, "monotonic", side_effect=[2, 2, 3, 4]))
        self.enterContext(patch.object(telemetry, "_memory", side_effect=OSError("private path")))
        self.enterContext(patch.object(telemetry, "_system_times", side_effect=[(0, 1), (0, 1), (1, 5), (2, 9)]))
        self.enterContext(patch.object(telemetry, "_process",
                                       side_effect=[proc, PermissionError(), proc, proc._replace(created=101)]))
        sampler = telemetry.ProcessSampler(15)
        sampler.sample()
        failed, recovered, reused = sampler.sample(), sampler.sample(), sampler.sample()
        self.assertIsNone(failed["memory_total_mib"])
        self.assertIsNone(failed["system_cpu_pct"])
        self.assertIsNone(failed["process_cpu_s"])
        self.assertNotIn("private path", json.dumps(failed))
        self.assertIsNone(recovered["process_cpu_pct"])
        self.assertEqual(recovered["process_cpu_s"], 5)
        self.assertIsNone(reused["process_cpu_s"])
        self.assertEqual(reused["system_cpu_pct"], 75)

    def test_windows_gpus_without_external_programs_or_identifiers(self):
        base = "\\Registry\\Machine\\System\\CurrentControlSet\\Control\\Video\\"
        paths = ["{intel-id}\\0000", "{intel-id}\\0001", "{amd-id}\\0000", "{unreadable}\\0000",
                 "{second-id}\\0000"]
        data = {
            "intel-id": {"DriverDesc": " Intel(R) UHD Graphics ", "DriverVersion": "1.2.3.4",
                         "HardwareInformation.MemorySize": (128 * 2**20).to_bytes(4, "little")},
            "amd-id": {"HardwareInformation.AdapterString": "AMD Radeon RX".encode("utf-16-le"),
                       "HardwareInformation.MemorySize": 0xffffffff,
                       "HardwareInformation.qwMemorySize": 16 * 2**30},
        }
        data["second-id"] = data["amd-id"]  # 同型号的两张卡仍各自列出。

        def open_key(root, path):
            if path.startswith("HARDWARE"):
                return nullcontext("video")
            for group in data:
                if group in path:
                    return nullcontext(data[group])
            raise PermissionError()

        registry = SimpleNamespace(
            HKEY_LOCAL_MACHINE=1, OpenKey=open_key, QueryInfoKey=lambda key: (0, len(paths), 0),
            EnumValue=lambda key, index: (f"\\Device\\Video{index}", base + paths[index], 1),
            QueryValueEx=lambda key, field: (key[field], 1),
        )
        with patch.dict(sys.modules, {"winreg": registry}):
            self.assertEqual(telemetry._windows_gpus(), [
                {"name": "Intel(R) UHD Graphics", "driver_version": "1.2.3.4", "vram_mib": 128},
                {"name": "AMD Radeon RX", "driver_version": None, "vram_mib": 16384},
                {"name": "AMD Radeon RX", "driver_version": None, "vram_mib": 16384},
            ])
        for value in (r"C:\private\user", r"PCI\VEN_1234&DEV_4321", "VEN_1234"):
            self.assertIsNone(telemetry._adapter({"DriverDesc": value}.get))

    def test_handle_is_closed_if_process_counter_fails(self):
        with patch.object(telemetry, "_kernel") as kernel:
            lib = kernel.return_value
            lib.OpenProcess.return_value = 0x100000001
            lib.GetProcessTimes.side_effect = OSError()
            self.assertIsNone(telemetry._read(telemetry._windows_process, 77))
            lib.CloseHandle.assert_called_once()
            self.assertEqual(lib.CloseHandle.call_args.args[0].value, 0x100000001)
            lib.GetProcessTimes.side_effect = None
            lib.K32GetProcessMemoryInfo.side_effect = PermissionError()
            sample = telemetry._windows_process(77)
            self.assertIsNone(sample.private)
            self.assertEqual(sample.cpu_s, 0)
            self.assertEqual(lib.CloseHandle.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows 显示适配器")
    def test_failed_probe_can_recover_at_next_read(self):
        gpu = {"name": "Intel UHD", "driver_version": None, "vram_mib": None}
        with patch.object(telemetry, "_windows_gpus", side_effect=[OSError(), [gpu]]), \
                patch.object(telemetry, "_windows_cores", side_effect=[OSError(), (6, 8)]), \
                patch.object(telemetry.os, "cpu_count", return_value=4), \
                patch.object(telemetry, "_memory", side_effect=[OSError(), (1024**3, 0)]):
            failed = telemetry.hardware_info()
            recovered = telemetry.hardware_info()
        self.assertEqual(failed["gpus"], [])
        self.assertIsNone(failed["cpu_physical_cores"])
        self.assertEqual(failed["cpu_logical_cores"], 4)
        self.assertEqual((recovered["cpu_physical_cores"], recovered["cpu_logical_cores"]), (6, 8))
        self.assertIsNone(failed["memory_total_mib"])
        self.assertEqual(recovered["gpus"], [gpu])
        self.assertEqual(recovered["memory_total_mib"], 1024)

    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "需要 Windows 或 Linux 计数器")
    def test_live_readings_do_not_start_external_commands(self):
        with patch("subprocess.Popen") as spawn:
            info = telemetry.hardware_info()
            sampler = telemetry.ProcessSampler(os.getpid())
            first = sampler.sample()
            time.sleep(.05)
            second = sampler.sample()
            spawn.assert_not_called()
        self.assertGreater(info["cpu_logical_cores"], 0)
        if os.name == "nt":
            self.assertGreater(info["cpu_physical_cores"], 0)
            self.assertLessEqual(info["cpu_physical_cores"], info["cpu_logical_cores"])
        self.assertGreater(info["memory_total_mib"], 0)
        self.assertGreater(second["interval_s"], 0)
        self.assertGreaterEqual(second["process_cpu_s"], first["process_cpu_s"])
        self.assertGreater(second["working_set_mib"], 0)
        self.assertGreaterEqual(second["peak_working_set_mib"], second["working_set_mib"])
        self.assertTrue(0 <= second["system_cpu_pct"] <= 100)
        self.assertTrue(0 <= second["memory_used_pct"] <= 100)
        if os.name == "nt":
            self.assertGreater(second["private_mib"], 0)
        json.dumps((info, first, second), allow_nan=False)
