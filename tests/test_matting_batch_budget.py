"""用模拟 CUDA 读数验证实时批量、推理分拆与无损传图，不加载模型。"""
import io
import json
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from core.matting import inference
from core.matting.workers import ben_worker, rmbg2_worker
from core.processors import transparent_processor as processor

GIB = 1024 ** 3


class DeviceProbe(unittest.TestCase):
    def setUp(self):
        torch = Mock()
        self.enterContext(patch.dict("sys.modules", {"torch": torch}))
        self.cuda = torch.cuda
        self.cuda.current_device.return_value = 1
        self.cuda.get_device_properties.return_value.total_memory = 12 * GIB
        self.cuda.memory_reserved.return_value = 2 * GIB
        self.cuda.memory_allocated.return_value = 2 * GIB

    def test_ben_refreshes_memory_at_each_ping(self):
        self.cuda.mem_get_info.side_effect = [(n * GIB, 12 * GIB) for n in (6, 2, 4, 7)]
        with patch("sys.stdin", io.StringIO('{"cmd":"ping"}\n' * 3)), \
                patch("sys.stdout", io.StringIO()) as output:
            ben_worker._serve("BEN3", None, "cuda", None, None)
        replies = list(map(json.loads, output.getvalue().splitlines()))
        self.assertEqual([r["event"] for r in replies], ["ready", "pong", "pong", "pong"])
        self.assertEqual([r["recommend_batch"] for r in replies], [3, 1, 2, 3])
        self.assertEqual(replies[1]["vram_free_bytes"], 2 * GIB)
        self.cuda.mem_get_info.assert_called_with(1)

    def test_cache_discount_reserve_and_per_model_limits(self):
        self.cuda.mem_get_info.return_value = (2 * GIB, 12 * GIB)
        self.cuda.memory_reserved.return_value = 5 * GIB
        ben = ben_worker._device_meta("cuda")
        self.assertEqual(ben["vram_cached_bytes"], 3 * GIB)
        self.assertEqual(ben["recommend_batch"], 2)
        self.assertEqual(rmbg2_worker._device_meta("cuda")["recommend_batch"], 1)
        self.cuda.memory_allocated.return_value = 5 * GIB
        self.assertEqual(ben_worker._device_meta("cuda")["recommend_batch"], 1)
        self.cuda.get_device_properties.return_value.total_memory = 7 * GIB
        self.cuda.memory_reserved.return_value = self.cuda.memory_allocated.return_value = GIB
        self.cuda.mem_get_info.return_value = (6 * GIB, 7 * GIB)
        self.assertEqual(ben_worker._device_meta("cuda")["recommend_batch"], 2)

    def test_unsupported_or_invalid_measurements_stay_serial(self):
        self.assertEqual(ben_worker._device_meta("cpu")["recommend_batch"], 1)
        self.cuda.current_device.assert_not_called()
        self.cuda.mem_get_info.side_effect = [(-1, 12 * GIB), RuntimeError("unavailable")]
        for _ in range(2):
            self.assertEqual(ben_worker._device_meta("cuda")["recommend_batch"], 1)

    def test_headroom_and_total_memory_both_limit_batches(self):
        self.cuda.memory_reserved.return_value = self.cuda.memory_allocated.return_value = GIB
        for total, free, ben, rmbg in (
            (4, 2.95, 1, 1), (4, 3, 2, 1),        # 至少预留 512 MiB
            (7.93, 3.2, 1, 1), (7.93, 3.3, 2, 1),  # 至少预留 10%
            (7.93, 5, 2, 2), (8, 5, 3, 2),
            (9.93, 7, 3, 2), (10, 7, 3, 3),
        ):
            with self.subTest(total=total, free=free):
                self.cuda.get_device_properties.return_value.total_memory = int(total * GIB)
                self.cuda.mem_get_info.return_value = (int(free * GIB), int(total * GIB))
                self.assertEqual(ben_worker._device_meta("cuda")["recommend_batch"], ben)
                self.assertEqual(rmbg2_worker._device_meta("cuda")["recommend_batch"], rmbg)

    def test_oom_detection_ignores_unrelated_words_in_filenames_and_errors(self):
        for message, expected in (
            ("missing room.png", False), ("zoom failed", False), ("boom", False),
            ("CUDA OOM!", True), ("OutOfMemoryError", True), ("HIP out of memory", True),
            ("CUBLAS_STATUS_ALLOC_FAILED", True), ("CUDNN_STATUS_ALLOC_FAILED", True),
        ):
            with self.subTest(message=message):
                self.assertEqual(inference._error_looks_oom(message), expected)
                for worker in (ben_worker, rmbg2_worker):
                    self.assertEqual(worker._is_oom(RuntimeError(message)), expected)


class DynamicMatting(unittest.TestCase):
    def setUp(self):
        manager = self.enterContext(patch.object(inference, "get_matting_manager")).return_value
        manager.get_default_model_id.return_value = "ben3"
        manager.get_device_preference.return_value = "auto"
        manager.resolve_weight_file.return_value = manager.resolve_model_dir.return_value = None
        manager.is_ready.return_value = True
        self.enterContext(patch.dict(inference._batch_caps, clear=True))
        self.enterContext(patch.dict(inference._sessions, clear=True))
        self.enterContext(patch.dict(inference._verified_model_envs, clear=True))
        self.enterContext(patch.object(inference._PersistentMattingWorker, "start",
                                       autospec=True, side_effect=self.start_worker))
        self.session = inference._get_or_create_session(
            "ben3", device="auto", weights_dir=None, weights_file=None,
        )
        self.session.start()
        self.recommendations = iter([3] * 10)
        self.calls = []
        self.inputs = []
        self.failures = {}
        self.processor = processor.TransparentImageProcessor()
        self.options = dict(self.processor.default_options(), enable_matting=True, matting_model="ben3")

    def start_worker(self, session):
        session._actual_device = "cuda"
        session._proc = Mock()
        session._proc.poll.return_value = None
        session._send_and_recv = self.exchange

    def exchange(self, req, timeout):
        if req["cmd"] == "ping":
            return dict(ok=True, event="pong", device="cuda", vram_gb=12,
                        vram_free_bytes=5 * GIB, vram_cached_bytes=0,
                        recommend_batch=next(self.recommendations))
        items = req.get("items", [req])
        self.calls.append(len(items))
        if exc := self.failures.get(len(self.calls)):
            raise exc
        for item in items:
            with Image.open(item["input"]) as img:
                self.inputs.append(img.tobytes())
                Image.new("L", img.size, 255).save(item["output"])
        return {"ok": True}

    def infer(self, n):
        images = [Image.new("RGB", (20 + i, 16), (i, 90, 240)) for i in range(n)]
        results = self.processor.matting_many(images, [self.options] * n)
        self.assertEqual(self.inputs, [im.tobytes() for im in images])
        return [details["matting_batch"] for _, details in results]

    def test_pressure_recovers_and_rechecks_before_dispatch(self):
        self.recommendations = iter([3, 1, 3, 2])
        self.assertEqual(self.processor.preferred_matting_batch_size(self.options), 3)
        self.assertEqual(self.infer(6), [1, 3, 3, 3, 2, 2])
        self.assertEqual(self.calls, [1, 3, 2])

    def test_fresh_reading_never_overrides_oom_cap(self):
        self.recommendations = iter([3, 2, 3])
        self.assertEqual(self.processor.preferred_matting_batch_size(self.options), 3)
        self.failures[1] = inference.MattingError("CUDA OOM", oom=True)
        self.assertEqual(self.infer(3), [1, 1, 1])
        self.assertEqual(self.calls, [2, 1, 1, 1])
        self.assertEqual(self.processor.preferred_matting_batch_size(self.options), 1)

    def test_oom_retry_and_remaining_items_report_actual_size(self):
        self.failures[1] = inference.MattingError("CUDA OOM", oom=True)
        self.assertEqual(self.infer(5), [2, 2, 2, 2, 1])
        self.assertEqual(self.calls, [3, 2, 2, 1])
        self.assertFalse(self.session.alive)
        self.assertEqual(self.processor.preferred_matting_batch_size(self.options), 2)

    def test_repeated_oom_steps_down_to_single_then_clear_releases_cap(self):
        self.failures = {n: inference.MattingError("CUDA OOM", oom=True) for n in (1, 2)}
        self.assertEqual(self.infer(5), [1] * 5)
        self.assertEqual(self.calls, [3, 2, 1, 1, 1, 1, 1])
        inference.shutdown_matting_workers()
        self.assertEqual(inference.get_batch_cap("ben3"), 1)
        self.assertIsNone(inference.get_batch_cap("ben2"))
        inference.clear_model_cache()
        self.assertIsNone(inference.get_batch_cap("ben3"))
        self.inputs.clear()
        self.assertEqual(self.infer(3), [3, 3, 3])

    def test_failed_last_image_after_shrink_is_not_retried_or_counted_as_two(self):
        self.failures = {1: inference.MattingError("CUDA OOM", oom=True),
                         3: inference.MattingError("tail failed", oom=True)}
        with self.assertRaisesRegex(inference.MattingError, "tail failed"):
            self.infer(3)
        self.assertEqual(self.calls, [3, 2, 1])
        self.assertEqual(inference.get_batch_cap("ben3"), 2)

    def test_worker_oom_flag_wins_over_legacy_text_detection(self):
        del self.session._send_and_recv
        for fields, expected in (({"oom": False}, False), ({}, True)):
            response = {"ok": False, "error": "OOM", **fields}
            with patch.object(self.session, "_read_json_line", return_value=response), \
                    self.assertRaises(inference.MattingError) as failure:
                self.session._send_and_recv({"cmd": "infer"}, 1)
            self.assertEqual(failure.exception.oom, expected)

    def test_switch_keeps_selected_model_only(self):
        other = inference._get_or_create_session("ben2", device="auto", weights_dir=None, weights_file=None)
        other.start()
        inference.shutdown_matting_workers(keep_model="ben3")
        self.assertTrue(self.session.alive)
        self.assertFalse(other.alive)
        self.assertEqual(list(inference._sessions.values()), [self.session])
        inference.shutdown_matting_workers()
        self.assertFalse(self.session.alive)
        self.assertEqual(inference._sessions, {})

    def test_non_oom_fallback_does_not_cap_next_batch(self):
        self.failures[1] = inference.MattingError("unsupported")
        self.assertEqual(self.infer(7), [1, 1, 1, 3, 3, 3, 1])
        self.assertEqual(self.calls, [3, 1, 1, 1, 3, 1])

    def test_cpu_and_refine_skip_gpu_probes(self):
        self.recommendations = iter([])
        self.assertEqual(self.processor.preferred_matting_batch_size(
            dict(self.options, matting_model="ben2", matting_refine=True)), 1)
        self.session._actual_device = "cpu"
        self.assertEqual(self.processor.preferred_matting_batch_size(self.options), 1)
        self.assertEqual(self.infer(2), [1, 1])
        self.assertEqual(self.calls, [1, 1])

    def test_prepared_single_and_tail_do_not_repeat_analysis(self):
        images = [Image.new("RGBA", (32, 36), "red")] * 4
        opts = dict(self.options, matting_smart=True)
        with patch.object(processor, "prepare_smart", wraps=processor.prepare_smart) as prepare:
            plans = [self.processor.prepare_matting(im, opts) for im in images]
            for start, end in ((0, 3), (3, 4)):
                output = self.processor.matting_many(images[start:end], [opts] * (end-start),
                                                     plans=plans[start:end])
                self.assertTrue(all(d["matting_smart"]["review"] for _, d in output))
            self.assertEqual(prepare.call_count, 4)
        with self.assertRaisesRegex(ValueError, "plans"):
            self.processor.matting_many(images, [opts] * len(images), plans=[])
