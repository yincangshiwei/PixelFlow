"""Windows 离线黑盒测试。只替换临时环境中的下载接口，实际创建、停止并重启进程。"""
import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import tempfile
import time
import venv

from frozen import Client


TRANSPORT = """
import os
import time
from pathlib import Path

def snapshot_download(local_dir, **kwargs):
    destination = Path(local_dir).resolve()
    assert destination == Path(TARGET)
    home = Path(HOME)
    mode = (home / "mode").read_text(encoding="utf-8")
    weights = destination / "model.safetensors"
    if mode == "success":
        weights.write_bytes(b"complete")
        return
    if mode == "empty":
        weights.touch()
        return
    weights.write_bytes(b"partial")
    marker = home / (mode + ".pid")
    staging = marker.with_suffix(".tmp")
    staging.write_text(str(os.getpid()), encoding="ascii")
    staging.replace(marker)
    time.sleep(45)
    raise AssertionError("测试进程没有随维护任务停止")
"""


def create_environment(home, target):
    env = home / "workspace/runtime/envs" / target.name / ".venv"
    venv.EnvBuilder(with_pip=False, symlinks=False).create(env)
    hub = env / "Lib/site-packages/modelscope/hub"
    hub.mkdir(parents=True)
    for package in (hub, hub.parent):
        (package / "__init__.py").touch()
    (hub / "snapshot_download.py").write_text(
        f"TARGET = {str(target)!r}\nHOME = {str(home)!r}\n" + TRANSPORT, encoding="utf-8"
    )


def wait_for(client, job, pid_file=None):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        status = client.call("runtime.get")["job"]
        assert status["id"] == job["id"], status
        if status["status"] != "running":
            assert pid_file is None, status
            return status
        if pid_file is not None and pid_file.is_file():
            return int(pid_file.read_text(encoding="ascii"))
        time.sleep(0.05)
    raise TimeoutError(status)


def interrupt(client, pid, job, crash):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE，仅等待下载进程退出
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        assert kernel.WaitForSingleObject(handle, 0) == 258
        if crash:
            client.child.kill()
            client.child.wait(timeout=10)
            client.child.stdin.close()
            client.child.stdout.close()
        else:
            client.call("runtime.cancel", id=job["id"])
            status = wait_for(client, job)
            assert status["status"] == "cancelled", status
        assert kernel.WaitForSingleObject(handle, 10000) == 0, "下载进程未停止"
    finally:
        kernel.CloseHandle(handle)


def check(exe, home):
    root = home / "workspace"
    target = root / "models/matting/ben2"
    sibling = target.parent / "rmbg2"
    filename = "model.safetensors"
    pending = root / "runtime/maintenance-pending.json"
    for model in (target, sibling):
        model.mkdir(parents=True)
        (model / filename).write_bytes(model.name.encode("ascii"))
    create_environment(home, target)
    client = Client(exe, home)
    try:
        for mode in ("cancel", "crash", "empty", "success"):
            (home / "mode").write_text(mode, encoding="utf-8")
            job = client.call("runtime.start", action="download", model="ben2")
            backup = target.with_name("ben2.backup-" + job["id"])
            partial = target.with_name("ben2.incomplete-" + job["id"])
            if mode in ("cancel", "crash"):
                pid = wait_for(client, job, home / (mode + ".pid"))
                assert pending.is_file() and (backup / filename).read_bytes() == b"ben2"
                assert (target / filename).read_bytes() == b"partial"
                interrupt(client, pid, job, mode == "crash")
                if mode == "crash":
                    assert pending.is_file()
                    client = Client(exe, home)
                    status = client.call("runtime.get")["job"]
                    assert status["id"] == job["id"] and status["stage"] == "recovery", status
                assert (partial / filename).read_bytes() == b"partial"
            else:
                status = wait_for(client, job)
                if mode == "success":
                    assert status["status"] == "completed", status
                    assert (backup / filename).read_bytes() == b"ben2"
                else:
                    assert status["status"] == "failed", status
                    assert (partial / filename).read_bytes() == b""
            assert not pending.exists()
            if mode != "success":
                assert not backup.exists()
            assert (target / filename).read_bytes() == (b"complete" if mode == "success" else b"ben2")
            assert (sibling / filename).read_bytes() == b"rmbg2"
            models = client.call("runtime.get")["models"]
            assert Path(models["ben2"]["weight"]) == target / filename
            assert not models["ben2"]["ready"] and not models["rmbg2"]["ready"]
            print(mode, "通过", flush=True)
    finally:
        if client.child.poll() is None:
            client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path, nargs="?")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("本测试需要 Windows Job Object")
    with tempfile.TemporaryDirectory(prefix="PF-维护恢复-") as folder:
        check(args.exe.resolve() if args.exe else None, Path(folder).resolve())
