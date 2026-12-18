"""只对本机刚构建并通过作者验签的 Windows 程序副本做拒绝启动测试。"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.adapters.paths import io_path
from tools.release.verify_release import verify


def run(program: Path):
    program = program.resolve(strict=True)
    if os.name != "nt" or not program.is_relative_to((ROOT / "dist/desktop").resolve()):
        raise ValueError("请指定本项目 dist/desktop 内的 Windows 签名程序")
    if not verify(program.parent):
        raise ValueError("来源核验失败，已停止测试")
    with tempfile.TemporaryDirectory(prefix="PF-integrity-") as temp:
        home = Path(temp).resolve()
        copy = home / "app"
        shutil.copytree(io_path(program.parent, tree=True), io_path(copy, tree=True),
                        ignore=shutil.ignore_patterns("workspace", "runtime", "models"))
        if not verify(copy):
            raise ValueError("副本核验失败")
        for i, (name, replacement) in enumerate((
            ("release.origin.sig", None),
            ("release.origin", b"changed"),
            ("resources/app/LICENSE", None),
            ("resources/app/dist/product.json", b"{}"),
            ("resources/app/dist/renderer/app.ico", b"changed"),
        )):
            file = copy / name
            original = file.read_bytes()
            if replacement is None:
                file.unlink()
            else:
                file.write_bytes(replacement)
            profile = home / f"profile-{i}"
            result = subprocess.run([copy / program.name, "--no-startup-window", "--disable-gpu",
                                     f"--user-data-dir={profile}"], cwd=home,
                                    capture_output=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
            if (result.returncode != 1 or "已停止启动".encode() not in result.stderr
                    or (profile / "workspace").exists()):
                raise AssertionError((name, result.returncode, result.stderr[-600:]))
            file.write_bytes(original)
            print("已拒绝改动副本，未启动引擎", name, flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
