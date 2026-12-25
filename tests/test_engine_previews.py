"""在引擎接口上核对预览重用、依赖变化及原图和成片的版本保护。"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from queue import Queue
from threading import Event, Thread
import time
from unittest.mock import patch, PropertyMock

from PIL import Image

from core.matting import inference
from core.processors.transparent_processor import TransparentImageProcessor
from engine.adapters.previews import TTL
from engine.interfaces.protocol import encode
from engine.interfaces.stdio import serve
from test_engine_features import LocalCase


class PreviewCache(LocalCase):
    def preview(self, feature="transparent_image", options=None, **params):
        args = dict(feature_id=feature, schema_version=1, purpose="draft", revision=1,
                    entry_id=self.ids[0], source_version=self.entries[0]["source_version"],
                    options=options or {}, viewport={"max_size": 512})
        return self.call("preview.request", **{**args, **params})

    def file(self, view):
        return self.data / "cache" / "previews" / (view["resource_id"] + ".png")

    def test_compressed_preview_is_the_decoded_file_including_size_search_and_warnings(self):
        for fmt in ("jpg", "webp"):
            for mode in ("quality", "size"):
                with self.subTest(fmt=fmt, mode=mode):
                    options = dict(enable_compress=True, output_format=fmt, quality=24,
                                   compress_mode=mode, target_size_kb=1, enable_dpi=True, dpi=360)
                    preview = self.preview("basic_process", options, viewport={
                        "max_size": 3072, "encoding_preview": True})
                    result, = self.success("basic_process", options, ids=self.ids[:1],
                                           policy={"mode": "custom", "root_dir": str(self.out / fmt / mode)})
                    details = preview["details"]
                    self.assertEqual(details["bytes"], Path(result["path"]).stat().st_size)
                    self.assertEqual(details["quality"], result["details"]["quality"])
                    self.assertEqual(details["warnings"], result["warnings"])
                    if mode == "size":
                        self.assertEqual(details["target_bytes"], 1024)
                        if fmt == "jpg":
                            self.assertGreater(details["bytes"], 1024)
                            self.assertTrue(any("超过目标" in msg for msg in details["warnings"]))
                    else:
                        self.assertNotIn("target_bytes", details)
                        self.assertEqual(details["quality"], 24)
                    with Image.open(self.file(preview)) as draft, Image.open(result["path"]) as saved:
                        self.assertEqual(draft.convert("RGBA").tobytes(), saved.convert("RGBA").tobytes())

    def test_compressed_tiles_reuse_full_image_and_gallery_skips_trial_encoding(self):
        from engine.adapters.image_outputs import preview_encoding
        opts = dict(enable_compress=True, quality=8, output_format="jpg")
        with patch("engine.adapters.previews.preview_encoding", wraps=preview_encoding) as encode_trial:
            gallery = self.preview("basic_process", opts, viewport={"max_size": 440, "encoding_preview": False})
            changed = self.preview("basic_process", {**opts, "quality": 72}, viewport={
                "max_size": 440, "encoding_preview": False})
            encode_trial.assert_not_called()
            self.assertEqual(gallery["resource_id"], changed["resource_id"])
            self.assertNotIn("bytes", gallery["details"])
            fit = self.preview("basic_process", opts, viewport={"max_size": 440, "encoding_preview": True})
            tile = self.preview("basic_process", opts, viewport={"max_size": 90, "encoding_preview": True,
                "tile": {"x": 10, "y": 4, "width": 60, "height": 45}})
            self.assertEqual(encode_trial.call_count, 1)
            self.assertEqual(fit["details"]["bytes"], tile["details"]["bytes"])
            with Image.open(self.file(fit)) as full, Image.open(self.file(tile)) as part:
                self.assertEqual(part.tobytes(), full.crop((10, 4, 70, 49)).tobytes())
            other = self.preview("basic_process", {**opts, "quality": 95})
            self.assertEqual(encode_trial.call_count, 2)
            with Image.open(self.file(fit)) as low, Image.open(self.file(other)) as high:
                self.assertNotEqual(low.tobytes(), high.tobytes())

    def test_upscale_reuses_result_but_checks_backend_before_hit(self):
        self.call("runtime.update", patch={"placeholder": True})
        first = self.preview("upscale")
        self.assertEqual((first["width"], first["height"]), (400, 200))
        self.assertIn("LANCZOS", first["details"]["backend"])
        with patch.object(self.engine.features, "transform", side_effect=AssertionError):
            again = self.preview("upscale", revision=2, slot="other")
        self.assertEqual(again["revision"], 2)
        self.assertEqual(first["resource_id"], again["resource_id"])
        self.call("runtime.update", patch={"placeholder": False})
        self.assertIn("放大", self.preview("upscale", error=True)["message"])

    def test_imagesr_native_result_reused_across_tiles_but_not_device_weights_or_options(self):
        backend = {"device": "auto", "files": {"weights": "v1"}}
        runtime = self.engine.runtime
        options = {"engine": "imagesr"}
        # 模拟成片超过常规缓存预算的情况。平移在同一张图内复用，切换后只保留新图。
        self.engine.previews.images.budget = 200 * 100 * 4
        with patch.object(runtime, "require_upscale"), patch.object(runtime, "snapshot", return_value=backend), \
                patch.object(self.engine.features, "transform", return_value=(
                    Image.new("RGB", (400, 200), "red"), {"backend": "ImageSR"})) as infer:
            fit = self.preview("upscale", options, viewport={"max_size": 80})
            tile = self.preview("upscale", options, revision=2, viewport={
                "max_size": 128, "tile": {"x": 240, "y": 40, "width": 100, "height": 100}})
            self.assertEqual((fit["pixel_width"], tile["pixel_width"]), (80, 100))
            self.assertEqual(tile["details"]["source_size"], (200, 100))
            self.assertEqual(tile["details"]["backend"], "ImageSR")
            self.assertEqual(infer.call_count, 1)
            self.assertEqual(self.engine.previews.images.size, 400 * 200 * 4)
            backend["device"] = "cpu"
            self.preview("upscale", options, viewport={"max_size": 80})
            backend["files"]["weights"] = "v2"
            self.preview("upscale", options, viewport={"max_size": 80})
            self.preview("upscale", {**options, "engines": {"imagesr": {"creativity": 3}}})
            self.assertEqual(infer.call_count, 4)
            self.assertEqual(len(self.engine.previews.images.items), 1)
            self.preview("upscale", options, purpose="source")
            self.assertLessEqual(self.engine.previews.images.size, self.engine.previews.images.budget)

    def test_ben3_cpu_preview_observes_its_own_stop_signal(self):
        from core.matting.trace import matting_stop
        started = Event()

        def predict(*args, **kwargs):
            stop = matting_stop()
            self.assertIsNotNone(stop)
            started.set()
            self.assertTrue(stop.wait(4))
            raise InterruptedError("抠图已取消")

        options = {"enable_matting": True, "matting_model": "ben3"}
        with ThreadPoolExecutor(max_workers=1) as pool, \
                patch.object(self.engine.runtime, "require_model"), \
                patch.object(self.engine.runtime, "snapshot", return_value={"device":"cpu"}), \
                patch("core.processors.transparent_processor.ensure_matting_session_ready", return_value={}), \
                patch("core.processors.transparent_processor.remove_background", side_effect=predict):
            result = pool.submit(self.preview, options=options, slot="main", revision=3, error=True)
            self.assertTrue(started.wait(3))
            self.assertFalse(self.call("preview.cancel", slot="main", revision=2)["cancelling"])
            self.assertTrue(self.call("preview.cancel", slot="main", revision=3)["cancelling"])
            self.assertEqual(result.result(timeout=2)["code"], "cancelled")

    def test_imagesr_cancel_wait_for_batch_does_not_enter_transform(self):
        started = Event()
        render = self.engine.features.render

        def enter(*args):
            started.set()
            return render(*args)

        with ThreadPoolExecutor(max_workers=1) as pool, self.engine.features.compute, \
                patch.object(self.engine.runtime, "require_upscale"), \
                patch.object(self.engine.runtime, "snapshot", return_value={"device": "cpu"}), \
                patch.object(self.engine.features, "render", side_effect=enter), \
                patch.object(self.engine.features, "transform") as transform:
            result = pool.submit(self.preview, "upscale", {"engine": "imagesr"}, slot="main", revision=3, error=True)
            self.assertTrue(started.wait(3))
            self.assertFalse(self.call("preview.cancel", slot="main", revision=2)["cancelling"])
            self.assertFalse(self.call("preview.cancel", slot="other", revision=3)["cancelling"])
            self.assertTrue(self.call("preview.cancel", slot="main", revision=3)["cancelling"])
            self.assertEqual(result.result(timeout=2)["code"], "cancelled")
            self.assertFalse(self.call("preview.cancel", slot="main", revision=3)["cancelling"])
            transform.assert_not_called()

    def test_stdio_cancels_queued_and_running_imagesr_without_holding_output_lock(self):
        incoming, replies, started = Queue(), Queue(), Queue()
        calls = []

        class Pipe:
            def readline(self, limit):
                return incoming.get(timeout=10)

            def write(self, payload):
                replies.put(json.loads(payload))

            def flush(self):
                pass

        def transform(feature, image, options, filename, order, cancelled):
            calls.append(order)
            started.put(order)
            end = time.monotonic() + 5
            while not cancelled() and time.monotonic() < end:
                time.sleep(.01)
            if cancelled():
                raise InterruptedError("已取消 ImageSR 放大")
            return image, {}

        def send(key, slot, revision, *, cancel=False):
            params = {"slot": slot, "revision": revision}
            if not cancel:
                params.update(feature_id="upscale", schema_version=1, purpose="draft", order=int(key),
                              entry_id=self.ids[0], source_version=self.entries[0]["source_version"],
                              options={"engine": "imagesr"}, viewport={"max_size": 80})
            incoming.put(encode({"protocol_version": 1, "request_id": key, "params": params,
                                 "method": "preview.cancel" if cancel else "preview.request"}))

        def receive(count):
            rows = [replies.get(timeout=3) for _ in range(count)]
            return {row["request_id"]: row for row in rows}

        with patch("engine.interfaces.stdio.Engine", return_value=self.engine), \
                patch.object(self.engine.runtime, "require_upscale"), \
                patch.object(self.engine.runtime, "snapshot", return_value={"device": "cpu"}), \
                patch.object(self.engine.features, "transform", side_effect=transform):
            server = Thread(target=serve, args=(Pipe(), Pipe(), self.data), daemon=True)
            server.start()
            try:
                send("1", "main", 1)
                self.assertEqual(started.get(timeout=3), 1)
                send("6", "main", True)
                self.assertEqual(receive(1)["6"]["error"]["code"], "invalid_request")
                send("2", "queued", 5)
                send("cancel-queued", "queued", 5, cancel=True)
                rows = receive(2)
                self.assertTrue(rows["cancel-queued"]["result"]["cancelling"])
                self.assertEqual(rows["2"]["error"]["code"], "cancelled")
                send("3", "main", 2)
                self.assertEqual(receive(1)["1"]["error"]["code"], "cancelled")
                self.assertEqual(started.get(timeout=3), 3)
                send("4", "main", 1)
                send("old", "main", 1, cancel=True)
                rows = receive(2)
                self.assertFalse(rows["old"]["result"]["cancelling"])
                self.assertEqual(rows["4"]["error"]["code"], "cancelled")
                send("current", "main", 2, cancel=True)
                rows = receive(2)
                self.assertTrue(rows["current"]["result"]["cancelling"])
                self.assertEqual(rows["3"]["error"]["code"], "cancelled")
                send("5", "main", 3)
                self.assertEqual(started.get(timeout=3), 5)
            finally:
                incoming.put(b"")
                server.join(timeout=3)
            self.assertFalse(server.is_alive())
            self.assertEqual(receive(1)["5"]["error"]["code"], "cancelled")
            self.assertEqual(calls, [1, 3, 5])
            self.assertFalse(list(self.engine.previews.directory.glob("*.png")))

    def test_ben3_candidates_partition_masks_and_protection_reuses_raw_prediction(self):
        runtime = self.engine.runtime
        options = dict(enable_matting=True, matting_model="ben3", enable_layout=False)

        def predict(image, *, hypothesis, **kwargs):
            mask = image.copy()
            mask.paste((200, 80, 20, 10 if hypothesis is None else 40 + hypothesis), (60, 25, 130, 70))
            return mask

        def center(**changes):
            result = self.preview(options={**options, **changes})
            with Image.open(self.file(result)) as image:
                return image.convert("RGBA").getpixel((75, 40))[3]

        with patch.object(runtime, "require_model"), patch.object(runtime, "snapshot", return_value={}), \
             patch("core.processors.transparent_processor.ensure_matting_session_ready", return_value={}), \
             patch("core.processors.transparent_processor.remove_background", side_effect=predict) as infer:
            self.assertEqual(center(), 10)
            self.assertEqual(center(matting_protect_interior=True), 255)
            self.assertEqual(center(alpha_threshold=1), 10)
            self.assertEqual(infer.call_count, 1)
            for candidate in (0, 1, 2):
                self.assertEqual(center(ben3_hypothesis=str(candidate)), 40 + candidate)
                self.assertEqual(center(ben3_hypothesis=str(candidate), matting_protect_interior=True), 255)
            self.assertEqual(center(ben3_hypothesis="0", alpha_threshold=2), 40)
            self.assertEqual([call.kwargs["hypothesis"] for call in infer.call_args_list], [None, 0, 1, 2])

    def test_model_device_and_refine_partition_inference_but_layout_and_viewport_reuse_it(self):
        runtime = self.engine.runtime
        weights = self.root / "weights.bin"
        weights.write_bytes(b"first")
        state = dict(weight=str(weights), python=str(self.files[1]), cuda=True, torch="test")
        options = dict(enable_matting=True, enable_layout=False, matting_model="ben2")
        with patch.object(runtime, "require_model"), patch.object(runtime, "_model_info", return_value=state), \
             patch.object(TransparentImageProcessor, "matting_many",
                          side_effect=lambda images, opts: [(images[0], {"matting_device": "cpu"})]) as infer:
            first = self.preview(options=options)
            self.assertEqual((first["width"], first["height"]), (150, 80))
            again = self.preview(options=options, revision=7)
            self.assertEqual(first["resource_id"], again["resource_id"])
            tile = self.preview(options=options, viewport={"max_size": 40, "tile": {
                "x": 5, "y": 3, "width": 20, "height": 10}})
            self.assertEqual(tile["pixel_width"], 20)
            self.assertNotEqual(tile["resource_id"], first["resource_id"])
            layout = self.preview(options=dict(options, enable_layout=True, canvas_w=250, canvas_h=260))
            self.assertEqual((layout["width"], layout["height"]), (250, 260))
            self.assertEqual(layout["details"]["matting_device"], "cpu")
            self.assertEqual(infer.call_count, 1)
            self.preview(options=dict(options, matting_refine=True))
            self.preview(options=dict(options, matting_model="rmbg2"))
            self.assertEqual(infer.call_count, 3)
            runtime.settings["device"] = "cpu"
            self.preview(options=options)
            self.assertEqual(infer.call_count, 4)
            weights.write_bytes(b"new version")
            changed = self.preview(options=options)
            self.assertNotEqual(changed["resource_id"], first["resource_id"])
            self.assertEqual(infer.call_count, 5)

    def test_existing_worker_is_retired_when_weights_change_at_same_path(self):
        weights = self.root / "weights.bin"
        weights.write_bytes(b"version 1")
        args = dict(model_id="ben2", device="cpu", weights_dir=str(self.root), weights_file=str(weights))
        with patch.object(inference, "_sessions", {}), \
             patch.object(inference._PersistentMattingWorker, "alive", new_callable=PropertyMock, return_value=True), \
             patch.object(inference._PersistentMattingWorker, "close") as close:
            before = inference._get_or_create_session(**args)
            self.assertIs(before, inference._get_or_create_session(**args))
            weights.write_bytes(b"replacement")
            self.assertIsNot(before, inference._get_or_create_session(**args))
            close.assert_called_once()

    def test_changed_layer_during_render_is_not_published(self):
        path = self.root / "label.png"
        Image.new("RGB", (56, 60), "red").save(path)
        options = dict(elements=[dict(type="image", asset=str(path), width=56, height=60)])
        render = self.engine.features.render

        def replace_after_read(*args):
            result = render(*args)
            Image.new("RGB", (20, 30), "green").save(path)
            return result

        with patch.object(self.engine.features, "render", side_effect=replace_after_read):
            error = self.preview("image_overlay", options, error=True)
        self.assertIn("外部资源已修改", error["message"])
        self.assertFalse(list(self.engine.previews.directory.glob("*.png")))

    def test_source_and_cached_png_replacement_and_removal(self):
        first = self.preview(purpose="source")
        self.file(first).write_bytes(b"changed")
        second = self.preview(purpose="source")
        self.assertNotEqual(first["resource_id"], second["resource_id"])
        self.assertFalse(self.file(first).exists())
        self.file(second).unlink()
        third = self.preview(purpose="source")
        self.assertTrue(self.file(third).is_file())
        self.assertNotEqual(second["resource_id"], third["resource_id"])
        Image.new("RGB", (33, 44), "red").save(self.files[0])
        self.assertIn("原图已修改", self.preview(purpose="source", error=True)["message"])
        versions = self.call("import.refresh", entry_ids=self.ids)["versions"]
        fresh = self.preview(purpose="source", source_version=versions[self.ids[0]])
        self.assertEqual((fresh["width"], fresh["height"]), (33, 44))
        self.assertNotEqual(fresh["resource_id"], third["resource_id"])

    def test_recent_hits_renew_expiry_and_eviction_removes_only_unused_pngs(self):
        previews = self.engine.previews
        previews.outputs.limit = 2
        with patch("engine.adapters.previews.time") as clock:
            clock.time.return_value = clock.monotonic.return_value = 100
            first = self.preview(purpose="source")
            second = self.preview(purpose="source", viewport={"max_size": 90})
            clock.time.return_value = clock.monotonic.return_value = 100 + TTL - 1
            renewed = self.preview(purpose="source", revision=3)
            self.assertEqual(first["resource_id"], renewed["resource_id"])
            self.assertGreater(renewed["expires_at"], first["expires_at"])
            third = self.preview(purpose="source", viewport={"max_size": 60})
            self.assertTrue(self.file(first).exists())
            self.assertFalse(self.file(second).exists())
            clock.time.return_value = clock.monotonic.return_value = 100 + TTL * 2
            after = self.preview(purpose="source")
            self.assertNotEqual(first["resource_id"], after["resource_id"])
            self.assertFalse(self.file(first).exists())
            self.assertFalse(self.file(third).exists())
            self.assertTrue(self.file(after).exists())
            self.assertEqual(previews.outputs.size, self.file(after).stat().st_size)

    def test_layer_replaced_and_removed_without_option_changes(self):
        path = self.root / "logo.png"
        layer = dict(type="image", asset=str(path), width=50, height=25, margin=0, anchor="bottom_right")
        options = dict(elements=[layer])
        Image.new("RGB", (50, 25), "red").save(path)
        first = self.preview("image_overlay", options)
        Image.new("RGB", (90, 45), "blue").save(path)
        second = self.preview("image_overlay", options)
        self.assertNotEqual(first["resource_id"], second["resource_id"])
        with Image.open(self.file(second)) as image:
            self.assertEqual(image.getpixel((180, 90)), (0, 0, 255, 255))
        path.unlink()
        self.assertIn("外部资源", self.preview("image_overlay", options, error=True)["message"])

    def assert_motion_matches(self, preview):
        motion = preview["motion"]
        boxes = preview["details"]["layer_boxes"]
        self.assertEqual(set(motion["layers"]), {str(box[0]) for box in boxes})
        with Image.open(self.file({"resource_id": motion["background"]})) as background:
            rebuilt = background.convert("RGBA")
        for i, x, y, width, height in boxes:
            with Image.open(self.file({"resource_id": motion["layers"][str(i)]})) as layer:
                self.assertEqual(layer.size, (width, height))
                rebuilt.alpha_composite(layer, (x, y))
        if preview["format"] == "jpg":
            rebuilt = Image.alpha_composite(Image.new("RGBA", rebuilt.size, "white"), rebuilt)
        with Image.open(self.file(preview)) as full:
            self.assertEqual(full.size, rebuilt.size)
            self.assertEqual(full.convert("RGBA").tobytes(), rebuilt.tobytes())

    def test_interactive_layers_keep_uncropped_alpha_text_ink_offset_and_visible_order(self):
        logo = self.root / "logo.png"
        Image.new("RGBA", (80, 40), (23, 202, 15, 220)).save(logo)
        picture = dict(type="image", asset=str(logo), width=80, margin=0, offsetX=-12,
                       opacity=50, keepInside=False)
        text = dict(type="text", content="Pixel", layoutMode="free", naturalText=True,
                    size=18, x=6, y=9, color="#A00000BA")
        options = dict(elements=[dict(type="image", visible=False), picture, dict(type="text"), text])
        view = {"max_size": 512, "interactive": True}
        plain = self.preview("image_overlay", options)
        self.assertNotIn("motion", plain)
        first = self.preview("image_overlay", options, viewport=view)
        self.assertEqual(self.file(plain).read_bytes(), self.file(first).read_bytes())
        self.assertEqual(first["details"], plain["details"])
        self.assertEqual(first["details"]["layer_boxes"][0], [1, -12, 0, 80, 40])
        self.assertEqual(set(first["motion"]["layers"]), {"1", "3"})
        with Image.open(self.file({"resource_id": first["motion"]["layers"]["1"]})) as layer:
            self.assertEqual(layer.getpixel((0, 0)), (23, 202, 15, 110))
        self.assert_motion_matches(first)
        picture["offsetX"] = 11
        moved = self.preview("image_overlay", options, revision=2, viewport=view)
        self.assertNotEqual(first["resource_id"], moved["resource_id"])
        self.assertEqual(first["motion"], moved["motion"])
        self.assert_motion_matches(moved)
        jpg = self.preview("image_overlay", {**options, "output_format": "jpg"}, viewport=view)
        self.assert_motion_matches(jpg)
        self.assertEqual(moved["motion"], jpg["motion"])
        for args in (dict(purpose="source", viewport=view),
                     dict(viewport={**view, "tile": {"x": 0, "y": 0, "width": 10, "height": 10}})):
            self.assertNotIn("motion", self.preview("image_overlay", options, **args))
        self.assertNotIn("motion", self.preview("image_overlay", {"elements": [{"type": "text"}]}, viewport=view))

    def test_motion_uses_the_last_applied_canvas_and_matches_single_save(self):
        source = dict(entry_id=self.ids[0], source_version=self.entries[0]["source_version"])
        base = self.call("single.apply", **source, feature_id="transparent_image",
                         options=dict(enable_layout=True, canvas_w=320, canvas_h=180))
        layer = dict(type="text", content="Example", size=20, boxWidth=50, margin=6,
                     anchor="bottom_right", offsetX=-7, offsetY=-5)
        options = dict(elements=[layer])
        view = {"max_size": 512, "interactive": True}
        original = self.preview("image_overlay", options, viewport=view)
        draft = self.preview("image_overlay", options, viewport=view, edit_id=base["edit_id"])
        self.assertNotEqual(original["motion"]["background"], draft["motion"]["background"])
        self.assertEqual(draft["details"]["layer_boxes"][0][1], 320 - 160 - 6 - 7)
        self.assert_motion_matches(draft)
        step = self.call("single.apply", **source, edit_id=base["edit_id"],
                         feature_id="image_overlay", options=options)
        path = self.root / "save.png"
        self.call("single.save", **source, edit_id=step["edit_id"], target=str(path))
        with Image.open(path) as saved, Image.open(self.file(draft)) as preview:
            self.assertEqual(saved.size, (320, 180))
            self.assertEqual(saved.convert("RGBA").tobytes(), preview.convert("RGBA").tobytes())

    def test_motion_cache_handles_expiry_replacement_and_missing_resources(self):
        def request():
            return self.preview("image_overlay", {"elements": [{"type": "text", "content": "A"}]},
                                viewport={"max_size": 512, "interactive": True})

        with patch("engine.adapters.previews.time") as clock:
            clock.time.return_value = clock.monotonic.return_value = 100
            first = request()
            clock.time.return_value = clock.monotonic.return_value = 100 + TTL - 1
            renewed = request()
            self.assertEqual(first["motion"], renewed["motion"])
            clock.time.return_value = clock.monotonic.return_value = 100 + TTL + 1
            self.assertEqual(first["resource_id"], request()["resource_id"])
            self.file({"resource_id": first["motion"]["background"]}).write_bytes(b"changed")
            second = request()
            self.assertNotEqual(first["motion"]["background"], second["motion"]["background"])
            self.assertEqual(first["motion"]["layers"], second["motion"]["layers"])
            self.file({"resource_id": second["motion"]["layers"]["0"]}).unlink()
            third = request()
            self.assertNotEqual(second["motion"]["layers"], third["motion"]["layers"])
            self.assert_motion_matches(third)
            clock.time.return_value = clock.monotonic.return_value = 100 + 3 * TTL
            expired = request()
            self.assertNotEqual(third["motion"]["background"], expired["motion"]["background"])
            self.assertNotEqual(third["motion"]["layers"], expired["motion"]["layers"])
            self.assert_motion_matches(expired)
        self.engine.previews.outputs.clear()
        with patch.object(self.engine.previews, "_publish_motion", side_effect=OSError):
            fallback = request()
        self.assertNotIn("motion", fallback)
        self.assertTrue(self.file(fallback).exists())

    def test_motion_thumbnails_are_bounded_independently_of_full_preview_and_layer_boxes(self):
        self.files[0].unlink()
        Image.new("RGB", (1640, 1440), "red").save(self.files[0])
        version = self.call("import.refresh", entry_ids=self.ids)["versions"][self.ids[0]]
        logo = self.root / "big-logo.png"
        Image.new("RGBA", (1200, 1200), (64, 89, 31, 80)).save(logo)
        layer = dict(type="image", asset=str(logo), width=1200, margin=0)
        draft = self.preview("image_overlay", dict(elements=[layer] * 6), source_version=version,
                             viewport={"max_size": 3072, "interactive": True})
        self.assertEqual((draft["pixel_width"], draft["pixel_height"]), (1640, 1440))
        self.assertEqual(draft["details"]["layer_boxes"][0][-2:], [1200, 1200])
        with Image.open(self.file({"resource_id": draft["motion"]["background"]})) as background:
            self.assertLessEqual(max(background.size), 1536)
        pixels = 0
        for token in draft["motion"]["layers"].values():
            with Image.open(self.file({"resource_id": token})) as part:
                self.assertLessEqual(max(part.size), 1024)
                pixels += part.width * part.height
        self.assertLessEqual(pixels, 4 * 1024 * 1024)

    def test_interactive_page_has_clean_background_and_reflows_reserved_layers_except_word(self):
        title = dict(type="text", content="Page", size=12, margin=0, anchor="top_center",
                     boxWidth=2, boxHeight=.6, placement="reserved")
        options = dict(width_cm=5, height_cm=4, count_per_page=2, max_cols=2, overlay_layers=[title])

        def page(fmt, interactive=True):
            return self.preview("img2doc", {**options, "format": fmt}, entry_ids=self.ids,
                                viewport={"max_size": 512, "interactive": interactive})

        for fmt in ("PDF", "PPTX"):
            title["offsetY"] = 0
            plain = page(fmt, False)
            first = page(fmt)
            self.assertNotIn("motion", plain)
            self.assert_motion_matches(first)
            self.assertEqual(self.file(first).read_bytes(), self.file(plain).read_bytes())
            title["offsetY"] = .3
            shifted = page(fmt)
            self.assert_motion_matches(shifted)
            self.assertNotEqual(first["motion"]["background"], shifted["motion"]["background"])
            self.assertEqual(first["motion"]["layers"], shifted["motion"]["layers"])
        self.assertNotIn("motion", page("DOCX"))

    def test_document_dependencies_include_other_members(self):
        options = dict(format="PDF", count_per_page=2, max_cols=2)
        first = self.preview("img2doc", options, entry_ids=self.ids)
        token = self.call("import.add", paths=[str(self.files[0])])["collection"]["id"]
        again = self.preview("img2doc", options, all_entries=token, revision=3)
        self.assertEqual(again["resource_id"], first["resource_id"])
        Image.new("RGB", (110, 80), "yellow").save(self.files[1])
        changed = self.preview("img2doc", options, entry_ids=self.ids)
        self.assertNotEqual(changed["resource_id"], first["resource_id"])
        self.assertNotEqual(self.file(changed).read_bytes(), self.file(first).read_bytes())
        single = self.preview("img2doc", options, entry_ids=self.ids[:1])
        self.assertNotEqual(changed["resource_id"], single["resource_id"])
        self.files[1].unlink()
        self.preview("img2doc", options, entry_ids=self.ids, error=True)

    def test_document_one_page_one_composition_but_entry_identity_and_dimensions_are_distinct(self):
        from engine.adapters.pages import compose, load_source
        opts = dict(count_per_page=2, max_cols=2, uniform_ratio_enabled=True)
        with patch("engine.features.registry.compose", wraps=compose) as render, \
                patch("engine.adapters.pages.load_source", wraps=load_source) as decode, \
                patch.object(self.engine.materials, "select", wraps=self.engine.materials.select) as select:
            first = self.preview("img2doc", opts, entry_ids=self.ids)
            second = self.preview("img2doc", opts, entry_ids=self.ids, order=2, revision=3,
                                  entry_id=self.ids[1], source_version=self.entries[1]["source_version"])
            self.assertEqual(first["resource_id"], second["resource_id"])
            self.assertEqual(first["details"]["source_size"], (200, 100))
            self.assertEqual(second["details"]["source_size"], (210, 100))
            self.assertEqual(second["version"], self.entries[1]["source_version"])
            self.assertEqual(second["revision"], 3)
            another = self.preview("img2doc", opts, entry_ids=self.ids, viewport={"max_size": 90})
            self.assertNotEqual(another["resource_id"], first["resource_id"])
            self.assertEqual(another["pixel_width"], 90)
            self.assertEqual(decode.call_count, 2)
            self.assertEqual(render.call_count, 1)
            self.assertEqual(sum(len(c.args[0]) > 1 for c in select.call_args_list), 1)
        self.call("import.remove", entry_ids=[self.ids[1]])
        self.preview("img2doc", opts, entry_ids=self.ids, error=True)

    def test_document_auto_ratio_rechecks_other_pages_including_without_notifications(self):
        opts = dict(count_per_page=1, uniform_ratio_enabled=True, uniform_ratio_mode="auto")
        extra = self.src / "花 3.png"
        Image.new("RGB", (210, 100), "red").save(extra)
        entry, = self.call("import.add", paths=[str(extra)])["entries"]
        ids = self.ids + [entry["entry_id"]]
        first = self.preview("img2doc", opts, entry_ids=ids)
        Image.new("RGB", (200, 100), "blue").save(extra)
        second = self.preview("img2doc", opts, entry_ids=ids)
        self.assertNotEqual(self.file(first).read_bytes(), self.file(second).read_bytes())
        self.engine.previews.pages.changes.close()  # 目录不支持通知时回退到逐项检查。
        Image.new("RGB", (210, 100), "green").save(extra)
        changed = self.preview("img2doc", opts, entry_ids=ids)
        self.assertEqual(self.file(first).read_bytes(), self.file(changed).read_bytes())
        extra.unlink()
        self.preview("img2doc", opts, entry_ids=ids, error=True)

    def test_document_rejects_other_member_changed_while_composing(self):
        render = self.engine.features.render_page

        def replace_after_read(*args):
            result = render(*args)
            Image.new("RGB", (60, 60), "green").save(self.files[1])
            return result

        with patch.object(self.engine.features, "render_page", side_effect=replace_after_read):
            error = self.preview("img2doc", dict(count_per_page=2), entry_ids=self.ids, error=True)
        self.assertIn("排版素材已修改", error["message"])
        self.assertFalse(list(self.engine.previews.directory.glob("*.png")))

    def test_result_hit_still_checks_actual_output(self):
        plan = self.plan("transparent_image", {"enable_layout": False}, ids=self.ids[:1])
        record = self.run_plan(plan)[-2]
        row = record["payload"]
        args = dict(feature_id="transparent_image", session_id=record["session_id"],
                    job_id=record["job_id"], entry_id=record["entry_id"], artifact="main",
                    output_version=row["output_version"], viewport={"max_size": 512})
        first = self.call("result.open", **args)
        again = self.call("result.open", revision=17, **args)
        self.assertEqual((again["resource_id"], again["revision"]), (first["resource_id"], 17))
        Image.new("RGB", (125, 32), "yellow").save(row["path"])
        self.assertIn("成片已修改", self.call("result.open", **args, error=True)["message"])
