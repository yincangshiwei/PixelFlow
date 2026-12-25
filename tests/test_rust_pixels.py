"""开发像素库需显式启用。冻结程序始终只读打包目录。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from core import rust_pixels


class PixelLoaderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.enterContext(patch.object(sys, "frozen", False, create=True))
        self.enterContext(patch.dict(os.environ, PF_DEV_PIXELS="1"))
        rust_pixels.bundled_pixels.cache_clear()
        self.addCleanup(rust_pixels.bundled_pixels.cache_clear)

    def test_development_uses_fixed_path_only_with_opt_in(self):
        expected = Path(rust_pixels.__file__).resolve().parents[1]/"build/native/pixels.dll"
        self.assertEqual(rust_pixels._library_path(), expected)
        for value in ("", "0", str(expected), "other.dll"):
            os.environ["PF_DEV_PIXELS"] = value
            self.assertIsNone(rust_pixels._library_path())
        del os.environ["PF_DEV_PIXELS"]
        self.assertIsNone(rust_pixels._library_path())

    def test_frozen_process_never_uses_the_development_copy(self):
        sys.frozen = True
        with patch.object(sys, "_MEIPASS", None, create=True):
            self.assertIsNone(rust_pixels._library_path())
        with patch.object(sys, "_MEIPASS", "engine", create=True):
            self.assertEqual(rust_pixels._library_path(), Path("engine/pixelflow_native/pixels.dll"))
        with patch.object(sys, "platform", "linux"):
            self.assertIsNone(rust_pixels._library_path())

    def test_missing_and_incompatible_library_are_cached_as_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            dll = Path(directory).resolve() / "pixels.dll"
            with patch.object(rust_pixels, "_library_path", return_value=dll), \
                    patch.object(rust_pixels, "RustPixels") as load:
                self.assertIsNone(rust_pixels.bundled_pixels())
                load.assert_not_called()
                dll.touch()
                for error in (AttributeError("old DLL"), OSError("load"), ValueError("self check")):
                    load.side_effect = error
                    load.reset_mock()
                    rust_pixels.bundled_pixels.cache_clear()
                    with self.assertLogs("engine.pixels", level="WARNING"):
                        self.assertIsNone(rust_pixels.bundled_pixels())
                    self.assertIsNone(rust_pixels.bundled_pixels())
                    load.assert_called_once_with(dll)
