"""复制成包程序到临时目录，仅限制这份副本写入，测试首开、导出和重开。"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def checked_files(directory):
    result = set()
    for line in (directory / "release.sha256").read_text(encoding="utf-8").splitlines():
        key, relative = line.split("  ", 1)
        file = directory / relative
        if not file.resolve().is_relative_to(directory) or not file.is_file():
            raise AssertionError("安装清单路径无效 " + relative)
        with file.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == key, relative
        result.add(file)
    result.add(directory / "release.sha256")
    assert result == {file for file in directory.rglob("*") if file.is_file()}
    return result


def run(executable):
    if os.name != "nt":
        raise SystemExit("需要 Windows")
    executable = executable.resolve(strict=True)
    if not (executable.parent / "release.sha256").is_file():
        raise ValueError("请指定解压目录内带清单的桌面主程序")
    with tempfile.TemporaryDirectory(prefix="PF 只读安装 ") as work:
        dest = Path(work).resolve() / "只读程序"
        shutil.copytree(executable.parent, dest)
        before = checked_files(dest)
        icacls = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
        # 仅禁止写文件、追加、新建目录和子项删除。临时目录本身的 ACL 可恢复。
        subprocess.run([icacls, dest, "/deny", "*S-1-1-0:(OI)(CI)(WD,AD,DC,DE)"],
                       check=True, capture_output=True)
        try:
            for folder in (dest, dest / "resources/app/dist", dest / "resources/engine"):
                try:
                    (folder / ".write-probe").touch(exist_ok=False)
                except PermissionError:
                    continue
                raise AssertionError("测试目录仍可写入")
            try:
                with (dest / "resources/app/dist/product.json").open("r+b"):
                    raise AssertionError("测试文件仍可写入")
            except PermissionError:
                pass
            result = subprocess.run(["node", "test/packaged.cjs", dest / executable.name],
                                    cwd=ROOT / "desktop", timeout=210,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env={**os.environ, "PF_PYTHON": sys.executable},
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            print(result.stdout.decode("utf-8", errors="replace"), end="")
            result.check_returncode()
            assert before == checked_files(dest)
            print("✓ 只读安装目录中的程序可运行，安装文件和清单保持原样")
        finally:
            subprocess.run([icacls, dest, "/remove:d", "*S-1-1-0"], check=True, capture_output=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    run(parser.parse_args().executable)
