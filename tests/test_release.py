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

    def simulate_build(self, *, package=APP_VERSION, product=APP_VERSION, lock=APP_VERSION, root=APP_VERSION):
        self.install_package()
        self.install_runtime()
        # 用空的 Linux 运行文件和模拟归档，保留真实的构建顺序、暂存和发布。
        (self.dist / "electron").touch()
        (self.desktop / "dist").mkdir(exist_ok=True)
        manifest = self.desktop / "package.json"
        pkg = {"version": "0.0.0", "devDependencies": {"electron": self.version}}
        manifest.write_text(json.dumps(pkg))

        def npm(*command, **_kwargs):
            if command[1:] == ("run", "build"):
                manifest.write_text(json.dumps({**pkg, "version": package}))
                (self.desktop / "dist/product.json").write_text(json.dumps({"NAME": "PixelFlow", "VERSION": product}))
                (self.desktop / "package-lock.json").write_text(json.dumps({
                    "version": lock, "packages": {"": {"version": root}},
                }))

        def archive(_app, out, _temp, tag, _product):
            (out / (tag + ".tar.gz")).touch()

        self.launch.side_effect = npm
        args = SimpleNamespace(edition="standard", tag="release", recipient=None, author_sign=False,
                               engine=self.desktop / "engine", dest=self.desktop / "out")
        with patch.object(build_desktop, "ROOT", self.desktop), \
             patch.dict(build_desktop.NATIVE, {sys.platform: "linux"}), \
             patch.object(build_desktop.platform, "machine", return_value="x86_64"), \
             patch.dict(sys.modules, unix=SimpleNamespace(linux=archive)), \
             patch.object(build_desktop, "resources") as resources:
            build_desktop.build(args)
            return resources.call_args.args[3]

    def test_build_uses_manifest_updated_by_npm(self):
        package = self.simulate_build()
        self.assertEqual(package["version"], APP_VERSION)
        tag = f"PixelFlow-{APP_VERSION}-linux-x64"
        target = self.desktop / "out" / tag
        self.assertTrue((target / (tag + ".tar.gz")).is_file())
        self.assertIn(tag + ".tar.gz", (target / "SHA256SUMS.txt").read_text())

    def test_build_rejects_inconsistent_or_invalid_versions(self):
        for field in ("product", "package", "lock", "root"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "版本不匹配"):
                self.simulate_build(**{field: "0.0.0"})
        with self.assertRaisesRegex(ValueError, "版本不匹配"):
            self.simulate_build(package="invalid", product="invalid", lock="invalid", root="invalid")
        self.assertFalse((self.desktop / "out").exists())


class BuildOutputTests(TestCase):
    def setUp(self):
        self.dest = Path(self.enterContext(TemporaryDirectory())) / "自定义输出"
        self.target = self.dest / "PixelFlow-2.0.0-rc.1-win-x64"

    def output(self):
        return build_desktop.build_output(self.target, "PixelFlow")

    def test_rebuild_replaces_complete_set_without_stale_files(self):
        with self.output() as stage:
            (stage/"PixelFlow").mkdir()
            (stage/"PixelFlow/old.dll").touch()
            (stage/"setup.exe").write_bytes(b"old")
            (stage/"artifacts.origin").touch()
            (stage/"artifacts.origin.sig").touch()
        other = self.dest / (self.target.name+"-local2")
        other.mkdir()
        (other/"keep").touch()
        with self.output() as stage:
            self.assertEqual(list(stage.iterdir()), [])
            (stage/"PixelFlow").mkdir()
            (stage/"PixelFlow/new.dll").touch()
            with (stage/"setup.exe").open("xb") as out:
                out.write(b"new")
            self.assertEqual((self.target/"setup.exe").read_bytes(), b"old")
        self.assertEqual((self.target/"setup.exe").read_bytes(), b"new")
        self.assertEqual(set(self.target.iterdir()), {self.target/"setup.exe", self.target/"PixelFlow"})
        self.assertEqual(list((self.target/"PixelFlow").iterdir()), [self.target/"PixelFlow/new.dll"])
        self.assertTrue((other/"keep").exists())
        self.assertEqual(set(self.dest.iterdir()), {self.target, other})

    def test_failed_packaging_keeps_previous_release(self):
        self.target.mkdir(parents=True)
        old = self.target/"package.zip"
        old.write_bytes(b"valid")
        with self.assertRaisesRegex(RuntimeError, "签名失败"):
            with self.output() as stage:
                (stage/"package.zip").write_bytes(b"partial")
                raise RuntimeError("签名失败")
        self.assertEqual(old.read_bytes(), b"valid")
        self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_failed_publish_restores_previous_directory(self):
        self.target.mkdir(parents=True)
        (self.target/"setup.exe").write_bytes(b"old")
        rename = Path.rename
        def fail_new(path, dest):
            if path == stage:
                raise PermissionError("文件被占用")
            return rename(path, dest)
        with patch.object(Path, "rename", fail_new), self.assertRaises(PermissionError) as caught:
            with self.output() as stage:
                (stage/"setup.exe").write_bytes(b"new")
        self.assertEqual((self.target/"setup.exe").read_bytes(), b"old")
        self.assertEqual((stage/"setup.exe").read_bytes(), b"new")
        self.assertIn(str(stage), caught.exception.__notes__[0])

    def lock_staging(self, code=5):
        rename = Path.rename
        def locked(path, dest):
            if path.name == "new" and dest == self.target:
                error = PermissionError("暂存文件不共享删除权限")
                error.winerror = code
                raise error
            return rename(path, dest)
        self.enterContext(patch.object(Path, "rename", locked))
        self.enterContext(patch.object(build_desktop.time, "sleep"))

    def test_locked_staging_copies_entire_release_and_finishes_with_checksums(self):
        self.lock_staging()
        original = build_desktop.copy_verified
        with patch.object(build_desktop, "copy_verified", wraps=original) as copy:
            for version in (b"first", b"replacement"):
                files = {"setup.exe": version, "PixelFlow/resources/app.dll": version,
                         "artifacts.origin.sig": b"signature", "SHA256SUMS.txt": b"manifest"}
                with self.output() as stage:
                    for name, contents in files.items():
                        file = stage/name
                        file.parent.mkdir(parents=True, exist_ok=True)
                        file.write_bytes(contents)
                self.assertEqual(Path(copy.call_args.args[0]).name, "SHA256SUMS.txt")
                for name, contents in files.items():
                    self.assertEqual((self.target/name).read_bytes(), contents)
                self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_bad_copy_restores_previous_and_keeps_new_original(self):
        self.lock_staging(32)
        self.target.mkdir(parents=True)
        (self.target/"setup.exe").write_bytes(b"old")
        def corrupt(source, dest):
            Path(dest).write_bytes(b"truncated")
            return dest
        with patch.object(build_desktop.shutil, "copy2", corrupt), self.assertRaisesRegex(OSError, "校验失败"):
            with self.output() as stage:
                (stage/"setup.exe").write_bytes(b"new")
        self.assertEqual((self.target/"setup.exe").read_bytes(), b"old")
        self.assertEqual((stage/"setup.exe").read_bytes(), b"new")

    def test_copy_keeps_local_data_without_duplicate_package(self):
        self.lock_staging()
        local = Path("PixelFlow/workspace/settings")
        (self.target/local).parent.mkdir(parents=True)
        (self.target/local).write_bytes(b"settings")
        with self.output() as stage:
            (stage/"PixelFlow").mkdir()
            (stage/"setup.exe").write_bytes(b"new")
        self.assertEqual((self.target/"setup.exe").read_bytes(), b"new")
        self.assertFalse((self.target/local).exists())
        self.assertEqual((stage.parent/"previous"/local).read_bytes(), b"settings")
        self.assertFalse(stage.exists())

    def test_copy_does_not_merge_into_another_build(self):
        self.lock_staging(33)
        with self.assertRaises(FileExistsError):
            with self.output() as stage:
                (stage/"setup.exe").write_bytes(b"new")
                # 模拟重试换名时，另一进程抢先建好了同名输出目录。
                def concurrent_build(_delay):
                    self.target.mkdir(exist_ok=True)
                    (self.target/"setup.exe").write_bytes(b"other")
                build_desktop.time.sleep.side_effect = concurrent_build
        self.assertEqual((self.target/"setup.exe").read_bytes(), b"other")
        self.assertEqual((stage/"setup.exe").read_bytes(), b"new")

    def test_transient_windows_file_lock_is_retried(self):
        locked = PermissionError("暂时占用")
        locked.winerror = 5
        with patch.object(Path, "rename", side_effect=[locked, None]) as rename, \
             patch.object(build_desktop.time, "sleep") as sleep:
            build_desktop.rename_output(self.dest/"new", self.target)
        self.assertEqual(rename.call_count, 2)
        sleep.assert_called_once()

    def test_failed_rollback_preserves_recovery_copy(self):
        self.target.mkdir(parents=True)
        (self.target/"setup.exe").write_bytes(b"old")
        rename = Path.rename
        def only_move_old(path, dest):
            if dest == self.target:
                raise PermissionError("目标被占用")
            return rename(path, dest)
        with patch.object(Path, "rename", only_move_old), self.assertRaisesRegex(OSError, "旧文件保留在"):
            with self.output() as stage:
                (stage/"setup.exe").write_bytes(b"new")
        self.assertEqual((stage.parent/"previous/setup.exe").read_bytes(), b"old")

    def test_local_data_kept_outside_new_release(self):
        for relative in ("PixelFlow/workspace/settings", "PixelFlow/models/weights",
                         "PixelFlow/runtime/python", "交付备注.txt"):
            with self.subTest(relative=relative):
                old = self.target/relative
                old.parent.mkdir(parents=True, exist_ok=True)
                old.write_bytes(b"personal")
                with self.output() as stage:
                    (stage/"PixelFlow").mkdir()
                self.assertFalse(old.exists())
                self.assertEqual((stage.parent/"previous"/relative).read_bytes(), b"personal")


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
