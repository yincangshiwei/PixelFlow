"""离线发行核验。临时密钥只用于本组测试，测试样本不会启动。"""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path, PureWindowsPath
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from tools.release import verify_release as verifier


def digest(data):
    return sha256(data).hexdigest()


class ReleaseVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 私钥只驻留本次测试进程内存，不写入磁盘或命令行。
        keys = subprocess.check_output(["node", "-e", """
            const keys = require('node:crypto').generateKeyPairSync('rsa', {modulusLength: 3072})
            console.log(JSON.stringify([keys.publicKey.export({type:'spki',format:'pem'}),
                                        keys.privateKey.export({type:'pkcs8',format:'pem'})]))
        """])
        cls.public, cls.private = json.loads(keys)

    def sign(self, files, kind="application"):
        record = dict(product="PixelFlow", version="2.0.0", kind=kind,
                      releaseId="43b0ca31-688a-49de-813c-c5ddc233a5ed", issuedAt="2026-12-18T07:30:00Z",
                      files={p: digest(data) for p, data in files.items()})
        proof = b"PixelFlow-Release-v1\n" + json.dumps(record).encode()
        signature = subprocess.check_output(["node", "-e", """
            const crypto = require('node:crypto')
            const [key, data] = JSON.parse(require('node:fs').readFileSync(0, 'utf8'))
            process.stdout.write(crypto.sign('sha256', Buffer.from(data), {
                key, padding:crypto.constants.RSA_PKCS1_PSS_PADDING, saltLength:32
            }))
        """], input=json.dumps([self.private, proof.decode()]).encode())
        return proof, signature

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        key = self.root / "public.pem"
        key.write_text(self.public, encoding="ascii")
        self.enterContext(patch.object(verifier, "PUBLIC_KEY", key))
        self.files = {"PixelFlow.exe": b"sample", "resources/app/LICENSE": b"PixelFlow",
                      "resources/app/dist/main.mjs": b"test", "resources/app/dist/product.json": b"{}"}
        self.files["release.origin"], self.files["release.origin.sig"] = self.sign(self.files)
        self.files["release.sha256"] = "".join(
            f"{digest(self.files[p])}  {p}\n" for p in sorted(self.files, key=PureWindowsPath)
        ).encode()

    def portable(self):
        path = self.root / "改过文件名.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.mkdir("resources/")
            for name, data in self.files.items():
                archive.writestr(name, data)
        return path

    def check(self, status, *args):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = verifier.main(list(map(str, args)))
        self.assertEqual(code, status, output.getvalue())
        return output.getvalue()

    def test_directory_skips_personal_data_and_reports_all_differences(self):
        folder = self.root / "versions" / "0123456789abcdef"
        for name, data in self.files.items():
            file = folder / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        for area in ("workspace", "runtime", "models"):
            (folder / area).mkdir()
            (folder / area / "本机数据").touch()
        self.assertIn("43b0ca31", self.check(0, folder))
        (folder / "resources/app/LICENSE").unlink()
        (folder / "PixelFlow.exe").write_bytes(b"changed")
        (folder / "extra.dll").touch()
        (folder / "release.sha256").write_bytes(b"changed")
        report = self.check(1, folder)
        for phrase in ("缺失 'resources/app/LICENSE'", "改动 'PixelFlow.exe'",
                       "额外 'extra.dll'", "改动 'release.sha256'"):
            self.assertIn(phrase, report)
        self.assertNotIn("本机数据", report)

    def test_signed_receipt_matches_renamed_setup_and_zip(self):
        setup, portable = self.root / "客户.exe", self.portable()
        setup.write_bytes(b"MZ_test")
        self.check(2, setup)
        proof, sig = self.sign({"original-Setup.exe": setup.read_bytes(),
                                "original.zip": portable.read_bytes()}, "artifacts")
        receipt = self.root / "artifacts.origin"
        receipt.write_bytes(proof)
        (self.root / "artifacts.origin.sig").write_bytes(sig)
        self.check(0, setup)
        self.check(0, portable, "--receipt", receipt)
        setup.write_bytes(b"MZ_altered")
        self.check(1, setup)
        self.files["resources/app/dist/main.mjs"] = b"changed"
        self.assertIn("改动 'resources/app/dist/main.mjs'", self.check(1, self.portable(), "--receipt", receipt))
        self.files["release.origin"], self.files["release.origin.sig"] = proof, sig
        self.assertIn("用途不匹配", self.check(2, self.portable()))

    def test_partial_lists_forged_proof_and_unsigned_builds_are_unverifiable(self):
        self.files["release.origin"], self.files["release.origin.sig"] = self.sign({"PixelFlow.exe": b"x"})
        self.assertIn("核心文件", self.check(2, self.portable()))
        self.files["release.origin"] += b" "
        self.assertIn("签名验证失败", self.check(2, self.portable()))
        del self.files["release.origin.sig"]
        self.check(2, self.portable())

    def test_missing_proof_compared_against_explicit_signed_reference(self):
        reference = self.root / "release.origin"
        reference.write_bytes(self.files.pop("release.origin"))
        signature = self.root / "release.origin.sig"
        signature.write_bytes(self.files.pop("release.origin.sig"))
        self.files["resources/app/LICENSE"] = b"edited"
        portable = self.portable()
        self.check(2, portable)
        folder = self.root / "copy"
        for name, data in self.files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for target in (portable, folder):
            output = self.check(1, target, "--reference", reference)
            self.assertIn("发行编号来自参考文件", output)
            self.assertIn("缺失 'release.origin.sig'", output)
            self.assertIn("改动 'resources/app/LICENSE'", output)
            self.assertIn("3/4", output)
        signature.write_bytes(b"fake")
        self.assertIn("签名验证失败", self.check(2, portable, "--reference", reference))

    def test_unsafe_zip_paths_are_rejected_before_reading_entries(self):
        # Windows 的 zipfile 写出时会自动把反斜杠转为正斜杠，单独检查原始文件名。
        with self.assertRaises(ValueError):
            verifier.check_name("other\\thing")
        for name in ("../outside", "x:stream", "PIXELFLOW.EXE"):
            with self.subTest(name=name):
                self.files[name] = b"unsafe"
                self.check(2, self.portable())
                del self.files[name]
        self.assertFalse((self.root / "outside").exists())
