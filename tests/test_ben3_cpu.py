"""对照脚本的输出约束和非覆盖行为。无模型、无推理库也能检查。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from tools.acceptance import ben3_cpu


class CpuValidationTests(unittest.TestCase):
    def test_validation_rejects_lossy_invalid_or_incomplete_results(self):
        with patch.object(ben3_cpu, "SHAPE", (1, 3, 2, 2)):
            valid = np.ones(ben3_cpu.SHAPE, np.float32)
            scores = np.array([[2., -3., 0.]], dtype=np.float32)
            ben3_cpu.validate(valid, scores)
            for array in (valid.astype(np.float16), valid[:, :1], valid * 1.1, -valid,
                          np.full_like(valid, np.nan), np.full_like(valid, np.inf)):
                with self.assertRaises(ValueError):
                    ben3_cpu.validate(array, scores)
            for array in (scores.astype(np.float16), scores[:, :2], np.full_like(scores, np.nan)):
                with self.assertRaises(ValueError):
                    ben3_cpu.validate(valid, array)

    def test_previous_graph_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            graph = Path(folder) / "published.onnx"
            candidate = Path(folder) / "candidate.onnx"
            candidate.write_bytes(b"ok")
            ben3_cpu.publish(candidate, graph)
            candidate = Path(folder) / "another.onnx"
            candidate.write_bytes(b"ok")
            ben3_cpu.publish(candidate, graph)
            candidate.write_bytes(b"different")
            with self.assertRaises(ValueError):
                ben3_cpu.publish(candidate, graph)
            self.assertEqual(graph.read_bytes(), b"ok")

    def test_warmup_excluded_and_nonidentical_result_not_promoted(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        directory = Path(temporary)
        self.enterContext(patch.object(ben3_cpu, "OUT", directory))
        self.enterContext(patch.object(ben3_cpu, "SHAPE", (1, 3, 2, 2)))
        x = np.zeros(ben3_cpu.SHAPE, np.float32)
        x.tofile(directory / "sample2.input.f32")
        calls = []

        def run(data):
            calls.append(data)
            return data, np.zeros((1, 3), np.float32)

        self.enterContext(patch.object(ben3_cpu, "runtime", return_value=(run, "test", 8)))
        self.enterContext(patch.object(ben3_cpu, "perf_counter", side_effect=[0, 8, 8, 10, 10, 11, 11, 14]))
        self.enterContext(patch.object(ben3_cpu, "compare", return_value={"identical": False}))
        row = ben3_cpu.measure("fused", 8, "sample2", 3)
        self.assertEqual(len(calls), 4)
        self.assertEqual(row["warmup_s"], 8)
        self.assertEqual(row["median_s"], 2)
        self.assertFalse(row["quality"]["identical"])
