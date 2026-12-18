"""直接打包、复用本机 Electron 以及版本校验。测试不访问网络。"""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from config import APP_VERSION
from tools.release import build_desktop, origin


class DesktopBuildTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.desktop = Path(tmp.name)
        self.package = self.desktop / "node_modules/electron"
        self.dist = self.package / "dist"
        self.version = "45.7.0"
        self.binary = self.dist / {
            "win32": "electron.exe", "darwin": "Electron.app/Contents/MacOS/Electron",
            "linux": "electron",
        }[sys.platform]
        self.package.mkdir(parents=True)
        self.enterContext(patch.object(build_desktop, "DESKTOP", self.desktop))
        self.enterContext(patch.object(build_desktop, "ELECTRON", self.dist))
        self.launch = self.enterContext(patch.object(build_desktop, "launch"))

    def install_package(self):
        (self.package / "package.json").write_text(json.dumps({"version": self.version}))

    def install_runtime(self, *_args, **_kwargs):
        self.binary.parent.mkdir(parents=True, exist_ok=True)
        self.binary.touch()
        (self.dist / "version").write_text(self.version)

    def test_first_build_prepares_runtime_once(self):
        self.install_package()
        self.launch.side_effect = self.install_runtime
        build_desktop.ensure_electron(self.version)
        build_desktop.ensure_electron(self.version)
        self.launch.assert_called_once_with("node", self.package / "install.js", cwd=self.desktop)

    def test_missing_or_wrong_node_package_never_runs_installer(self):
        with self.assertRaisesRegex(ValueError, "npm"):
            build_desktop.ensure_electron(self.version)
        self.install_package()
        with self.assertRaisesRegex(ValueError, "npm"):
            build_desktop.ensure_electron("0.0.0")
        self.launch.assert_not_called()

    def test_invalid_or_incomplete_runtime_fails_before_packaging(self):
        self.install_package()
        with self.assertRaisesRegex(ValueError, "Electron"):
            build_desktop.ensure_electron(self.version)
        self.install_runtime()
        (self.dist / "version").write_text("0.0.0")
        with self.assertRaisesRegex(ValueError, "Electron"):
            build_desktop.ensure_electron(self.version)


class DesktopVersionTests(TestCase):
    def test_icon_contains_taskbar_and_high_dpi_sizes(self):
        from PIL import Image
        with Image.open(build_desktop.ROOT/"resources/app.ico") as ico:
            for side in (16,20,24,32,40,48,64,96,128,256):
                self.assertIn((side,side),ico.ico.sizes())
                frame=ico.ico.getimage((side,side))
                self.assertEqual(frame.getpixel((side//2,side//6)), (8,120,105,255))
                self.assertEqual(frame.getpixel((0,0))[3],0)

    def test_application_and_npm_versions_agree(self):
        desktop = Path(__file__).resolve().parents[1] / "desktop"
        package = json.loads((desktop / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((desktop / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(APP_VERSION, package["version"])
        self.assertEqual(APP_VERSION, lock["version"])
        self.assertEqual(APP_VERSION, lock["packages"][""]["version"])

    def test_license_metadata_points_to_repository_terms(self):
        root = build_desktop.ROOT
        app = root / "desktop"
        pkg = json.loads((app / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((app / "package-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["license"], lock["packages"][""]["license"])
        self.assertTrue(pkg["license"].startswith("SEE LICENSE IN "))
        self.assertEqual((app / pkg["license"].removeprefix("SEE LICENSE IN ")).resolve(strict=True), root / "LICENSE")


class AuthorReleaseTests(TestCase):
    def test_missing_pwsh_uses_windows_powershell_to_start_key_script(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            system = root / "System32/WindowsPowerShell/v1.0/powershell.exe"
            system.parent.mkdir(parents=True)
            system.touch()
            sample = root / "sample.txt"
            sample.write_text("demo")
            with patch.dict(os.environ, SystemRoot=temp, LOCALAPPDATA=temp), \
                 patch.object(origin.shutil, "which", return_value=None), \
                 patch.object(origin.subprocess, "run") as launch:
                release = origin.AuthorRelease("standard", None)
                release.sign({"NAME":"PixelFlow", "VERSION":APP_VERSION}, root, [sample], "application")
                launch.assert_called_once_with([
                    str(system), "-NoProfile", "-NonInteractive", "-File", str(origin.HERE / "author-key.ps1"),
                    "sign", "-File", str(root / "release.origin"), "-Signature", str(root / "release.origin.sig")
                ], check=True)

    def test_private_build_and_delivery_record_require_signing(self):
        for edition, recipient in (("studio", None), ("standard", "order")):
            with self.subTest(edition=edition), self.assertRaisesRegex(ValueError, "签名"):
                build_desktop.build(SimpleNamespace(edition=edition, recipient=recipient,
                                                    author_sign=False, tag="test"))

    def test_delivery_reference_stays_in_private_ledger(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            out = home / "public"
            app = out / "PixelFlow"
            app.mkdir(parents=True)
            product = {"NAME": "PixelFlow", "VERSION": APP_VERSION}
            # 这里只测数据边界。签名和验签分别由密钥自测及发行文件测试覆盖。
            with patch.dict(os.environ, LOCALAPPDATA=str(home / "account")), \
                 patch.object(origin.shutil, "which", return_value="pwsh"), \
                 patch.object(origin.subprocess, "run") as sign:
                release = origin.AuthorRelease("internal-edition", "private-recipient")
                for directory, name, kind in ((app, "release.origin", "application"),
                                              (out, "artifacts.origin", "artifacts")):
                    sample = directory / "sample"
                    sample.write_bytes(b"test")
                    release.sign(product, directory, [sample], kind)
                    (directory / (name + ".sig")).write_bytes(b"test signature")
                    data = (directory / name).read_bytes()
                    self.assertNotIn(b"internal-edition", data)
                    self.assertNotIn(b"private-recipient", data)
                    self.assertEqual(json.loads(data.removeprefix(origin.PREFIX))["releaseId"], release.release_id)
                self.assertEqual(sign.call_count, 2)
                release.archive(app, out)
                self.assertTrue(release.records.is_relative_to(home / "account"))
                record = json.loads((release.records / "record.json").read_text(encoding="utf-8"))
                self.assertEqual(record["recipient"], "private-recipient")
                self.assertEqual(record["edition"], "internal-edition")
                self.assertFalse(list(out.rglob("record.json")))
                self.assertNotEqual(release.release_id, origin.AuthorRelease("internal-edition", None).release_id)
