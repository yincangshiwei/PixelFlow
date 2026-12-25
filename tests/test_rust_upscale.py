"""只检查放大图像素和帧传递。模型、DLSS 进程均使用替身。"""
import io
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from core import rust_pixels
from core.rust_upscale import UpscalePixelsMixin
from core.upscale import dlss5, dlss5_session, imagesr


class UpscalePixelTests(unittest.TestCase):
    def test_every_alpha_value_with_and_without_protection(self):
        size = (256, 2)
        mask = bytes(range(256)) * 2
        alpha = Image.frombytes("L", size, mask)
        colors = bytes((45, 222, 7, 203)) * len(mask)
        backends = [None]
        if (native := rust_pixels.bundled_pixels()) is not None:
            backends.append(native)
        for backend in backends:
            for protect in (False, True):
                with self.subTest(native=backend is not None, protect=protect), \
                        patch.object(rust_pixels, "bundled_pixels", return_value=backend):
                    frame = bytearray(colors)
                    expected = bytearray(colors)
                    expected[3::4] = mask
                    if protect:
                        expected[:4] = expected[1024:1028] = bytes(4)
                    result = dlss5._finish_frame(frame, size, size, alpha, protect)
                    if backend is not None:
                        self.assertEqual(frame, expected)
                    del frame
                    self.assertEqual(result.tobytes(), expected)
                    self.assertEqual(alpha.tobytes(), mask)
                    result.putpixel((0, 0), (1, 2, 3, 4))
                    self.assertEqual(result.getpixel((0, 0)), (1, 2, 3, 4))

    def test_invalid_library_and_unsafe_buffers_are_rejected(self):
        backend = UpscalePixelsMixin()
        backend.module = Mock()
        # 错库返回成功但未修改帧时，自检也要拒绝。
        with self.assertRaisesRegex(ValueError, "基准不同"):
            backend.init_upscale()
        backend.module.reset_mock()
        for frame, mask in [(b"abcd", b"x"), (bytearray(8), b"x"),
                            (bytearray(4), bytearray(1)), (bytearray(), b"")]:
            with self.assertRaises(ValueError):
                backend.restore_upscale_alpha(frame, mask, False)
        backend.module.upscale_alpha.assert_not_called()

    def test_failed_native_call_restores_with_pillow(self):
        backend = Mock()
        backend.restore_upscale_alpha.side_effect = RuntimeError("unavailable")
        size = (2, 1)
        with patch.object(rust_pixels, "bundled_pixels", return_value=backend), \
                self.assertLogs("engine.pixels", level="WARNING"):
            result = dlss5._finish_frame(bytearray(b"abcdefgh"), size, size,
                                         Image.frombytes("L", size, b"\0\x01"), True)
        self.assertEqual(result.tobytes(), bytes(4) + b"efg\x01")

    def test_odd_size_resizes_before_alpha_and_opaque_frames_stay_rgb(self):
        src, dst = (65, 67), (66, 68)
        image = Image.new("RGBA", src, (29, 83, 111, 123))
        image.putpixel((1, 1), (90, 13, 35, 0))
        reference = image.resize(dst, Image.Resampling.LANCZOS)
        with patch.object(rust_pixels, "bundled_pixels") as native:
            for alpha in (None, Image.new("L", dst, 145)):
                result = dlss5._finish_frame(bytearray(image.tobytes()), src, dst, alpha, True)
                expected = reference.convert("RGB")
                if alpha is not None:
                    expected.putalpha(alpha)
                self.assertEqual((result.mode, result.tobytes()), (expected.mode, expected.tobytes()))
            native.assert_not_called()

    def test_rgb_uses_plain_frame_colors_even_when_the_worker_alpha_is_zero(self):
        size = (2, 1)
        frame = bytearray(b"rgb\0xyz\x01")
        with patch.object(rust_pixels, "bundled_pixels") as native:
            result = dlss5._finish_frame(frame, size, size, None, True)
            self.assertEqual((result.mode, result.tobytes()), ("RGB", b"rgbxyz"))
            native.assert_not_called()

    def test_frame_reader_returns_an_independent_buffer_per_call(self):
        payload = b"abcdefgh"
        packet = struct.pack(dlss5_session.OUT_HEADER_FORMAT, dlss5_session.OUT_MAGIC, 0, 1, 8, 1, 0)
        session = dlss5_session.DLSS5Session.__new__(dlss5_session.DLSS5Session)
        session.cancel = Mock()
        session.cancel.is_set.return_value = False
        session.info = SimpleNamespace(render_width=1, render_height=1, output_width=2, output_height=1)
        session._proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO((packet + payload) * 2))
        session._sent = 0
        first = session.process_frame(index=0, rgba=bytes(4))
        second = session.process_frame(index=0, rgba=bytearray(4))
        first[0] = 0
        self.assertEqual(second, payload)

    def test_dlss_reuses_middle_frame_and_checks_final_session(self):
        source = Image.new("RGBA", (64, 64), (5, 7, 13, 1))
        params = dict(use_multi_pass=True, target_scale=4.0, protect_transparent=True)
        sessions = [Mock(render_width=n, render_height=n) for n in (64, 128)]
        middle = bytearray(b"abcd") * 128**2
        sessions[0].process_frame.return_value = middle
        sessions[1].process_frame.return_value = bytearray(b"efgh") * 256**2
        entries = [SimpleNamespace(session=session, sent=0) for session in sessions]
        with patch.object(dlss5, "preflight", return_value=(SimpleNamespace(gpu=None), None)), \
                patch.object(dlss5, "_acquire_session", side_effect=entries), \
                patch.object(dlss5, "_release_session"):
            result, details = dlss5.upscale_image(source, params, placeholder=False)
        self.assertIs(sessions[1].process_frame.call_args.kwargs["rgba"], middle)
        sessions[0].verify_feature_18.assert_not_called()
        sessions[1].verify_feature_18.assert_called_once()
        self.assertTrue(details["feature_18_verified"])
        self.assertEqual(result.tobytes(), b"efg\x01" * 256**2)
        self.assertEqual(source.getpixel((0, 0)), (5, 7, 13, 1))

    def test_imagesr_source_modes_and_detached_result(self):
        size = (3, 1)
        rgba = Image.frombytes("RGBA", size, b"rgb\0abc\x01def\xff")
        keyed = rgba.convert("RGB")
        keyed.info["transparency"] = keyed.getpixel((0, 0))
        palette = rgba.convert("RGB").convert("P")
        palette.info["transparency"] = palette.getpixel((0, 0))
        for source in (rgba, rgba.convert("LA"), rgba.convert("RGB"), keyed, palette):
            with self.subTest(mode=source.mode), tempfile.TemporaryDirectory() as folder:
                source.encoderinfo = {"compress_level": 8}
                before = source.tobytes(), source.info.copy(), vars(source).get("encoderconfig")
                path = Path(folder) / "in.png"
                alpha = imagesr._write_source(source, path)
                if source.has_transparency_data:
                    self.assertEqual(alpha.tobytes(), source.convert("RGBA").getchannel("A").tobytes())
                else:
                    self.assertIsNone(alpha)
                self.assertEqual(before, (source.tobytes(), source.info, vars(source).get("encoderconfig")))
                self.assertEqual(source.encoderinfo, {"compress_level": 8})
                result = imagesr._read_result(path, size)
            self.assertIsNone(result.format)
            self.assertFalse(path.exists())
            self.assertEqual(result.tobytes(), source.convert("RGB").tobytes())
            result.putpixel((0, 0), (0, 0, 0))
            self.assertEqual(source.tobytes(), before[0])

    def test_imagesr_falls_back_to_copy_if_a_shared_view_is_unavailable(self):
        image = Image.new("RGB", (2, 1), (2, 7, 11))
        # 模拟没有 _new 接口的 Pillow，实现公开的 load()/copy() 即可。
        source = SimpleNamespace(load=image.load, copy=image.copy)
        result = imagesr._rgb_view(source)
        self.assertIsNot(image, result)
        self.assertEqual(result.tobytes(), image.tobytes())
