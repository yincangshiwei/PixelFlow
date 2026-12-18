"""Windows 发行证明。私钥只由本机 PowerShell 密钥工具解封。"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

HERE = Path(__file__).resolve().parent
PREFIX = b"PixelFlow-Release-v1\n"


class AuthorRelease:
    def __init__(self, edition: str, recipient: str | None):
        if not (HERE.parents[1] / "resources/author-public.pem").is_file():
            raise FileNotFoundError("缺少作者公钥，请先在作者电脑上初始化签名密钥")
        # 未将 pwsh 加入 PATH 时，由系统 PowerShell 启动同一份密钥脚本并定位 7.4+。
        self.pwsh = shutil.which("pwsh.exe")
        if not self.pwsh:
            system = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            if not system.is_file():
                raise FileNotFoundError("未找到 Windows PowerShell 或 PowerShell 7.4+")
            self.pwsh = str(system)
        self.release_id = str(uuid4())
        self.issued_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.edition = edition
        self.recipient = recipient
        self.records = Path(os.environ["LOCALAPPDATA"]) / "PixelFlow/Signing/releases" / self.release_id

    def sign(self, product, directory: Path, files: list[Path], kind: str):
        name = {"application": "release.origin", "artifacts": "artifacts.origin"}[kind]
        hashes = {}
        for file in files:
            with file.open("rb") as stream:
                hashes[file.relative_to(directory).as_posix()] = file_digest(stream, "sha256").hexdigest()
        record = dict(kind=kind, product=product["NAME"], version=product["VERSION"],
                      releaseId=self.release_id, issuedAt=self.issued_at, files=hashes)
        proof = directory / name
        with proof.open("xb") as stream:
            stream.write(PREFIX + json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        subprocess.run([self.pwsh, "-NoProfile", "-NonInteractive", "-File",
                        str(HERE / "author-key.ps1"), "sign", "-File", str(proof),
                        "-Signature", str(directory / (name + ".sig"))], check=True)

    def archive(self, app: Path, out: Path):
        # 接收方与内部发行配置标识不写入公开证明、安装包或版本库。
        self.records.mkdir(parents=True, exist_ok=False)
        for folder, name in ((app, "release.origin"), (out, "artifacts.origin")):
            for suffix in ("", ".sig"):
                shutil.copyfile(folder / (name + suffix), self.records / (name + suffix))
        record = {"releaseId": self.release_id, "issuedAt": self.issued_at,
                  "edition": self.edition, "recipient": self.recipient}
        (self.records / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")
        print("作者签名已完成，发行记录", self.records, flush=True)
