"""Windows 同名构建验收。只在临时目录内用真实共享句柄锁定模拟产物，无需签名密钥。"""
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.release.build_desktop import build_output

SETUP = "PixelFlow-Setup.exe"
EXE = "PixelFlow/PixelFlow.exe"


@contextmanager
def share_read_only(file: Path):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    # GENERIC_READ、FILE_SHARE_READ、OPEN_EXISTING，不共享写和删除权限。
    handle = kernel.CreateFileW(str(file), 0x80000000, 1, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        if not kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())


def fixture(folder: Path, version: bytes):
    files = {SETUP: b"setup-" + version, "PixelFlow.zip": b"zip-" + version}
    files["SHA256SUMS.txt"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    files[EXE] = b"app-" + version
    files["PixelFlow/resources/" + version.decode() + ".dll"] = b"runtime-" + version
    for prefix in ("artifacts.origin", "PixelFlow/release.origin"):
        files[prefix] = b"fixture-" + version
        files[prefix + ".sig"] = b"test-only-" + version
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return files


def contents(folder: Path):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def locked_stage(target: Path, existing: bool):
    previous = fixture(target, b"old") if existing else None
    locked = SETUP if existing else EXE
    with ExitStack() as handles:
        with build_output(target, "PixelFlow") as stage:
            fresh = fixture(stage, b"new")
            handles.enter_context(share_read_only(stage / locked))
            assert (stage / locked).read_bytes() == fresh[locked]
            try:
                stage.rename(stage.with_name("probe"))
            except OSError as exc:
                assert exc.winerror in (5, 32, 33), exc
                print(f"Confirmed WinError {exc.winerror}: {locked}", flush=True)
            else:
                raise AssertionError("未能重现暂存目录被占用")
            if existing:
                assert contents(target) == previous
            else:
                assert not target.exists()
        assert contents(target) == fresh
        # 已验证换入成功，清理时只应剩下仍被锁定的文件。
        assert contents(stage.parent) == {"new/" + locked: fresh[locked]}
    assert contents(target) == fresh


def locked_destination(target: Path):
    previous = fixture(target, b"old")
    with share_read_only(target / EXE):
        try:
            with build_output(target, "PixelFlow") as stage:
                fresh = fixture(stage, b"new")
        except OSError as exc:
            assert exc.winerror in (5, 32, 33), exc
            assert contents(target) == previous
            assert contents(stage) == fresh
            assert any(str(stage) in note for note in exc.__notes__)
        else:
            raise AssertionError("占用中的旧程序被覆盖")
    assert contents(target) == previous


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("仅适用于 Windows")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="PF 同名构建 ", dir=build) as tmp:
        home = Path(tmp)
        locked_stage(home / "首次构建", False)
        locked_stage(home / "同名覆盖", True)
        locked_destination(home / "旧程序占用")
    print("PASS: locked staging, replacement and protected old build")
