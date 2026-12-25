"""用项目 Python 运行。先由 ben3_export.py 生成样本，再测正式 BEN3 单图路径。

每个设备独立启动三次，每轮先后发送两个单图请求。每次计时均到子进程
同步完成并应答为止，单图请求包含读取 PNG、原图尺寸还原和写入蒙版。
"""
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/acceptance/ben3-ort"
WEIGHTS = ROOT / "models/matting/ben3/ben3.safetensors"
PYTHON = ROOT / "runtime/envs/ben3/.venv/Scripts/python.exe"


def dedicated_gpu_mib(pid: int) -> float | None:
    """读取该 PID 在各适配器上的当前专用显存总和，单位 MiB。没有有效采样时返回 None。"""
    if os.name != "nt" or pid <= 0:
        return None
    import ctypes as c
    from ctypes import wintypes as w

    class Value(c.Structure):
        # PDH_FMT_COUNTERVALUE 的联合字段按 PDH_FMT_LARGE 读取。
        _fields_ = [("status", w.DWORD), ("value", c.c_longlong)]

    class Item(c.Structure):
        _fields_ = [("name", w.LPWSTR), ("counter", Value)]

    try:
        pdh = c.WinDLL("pdh")
        pdh.PdhOpenQueryW.argtypes = [w.LPCWSTR, c.c_size_t, c.POINTER(w.HANDLE)]
        pdh.PdhAddEnglishCounterW.argtypes = [w.HANDLE, w.LPCWSTR, c.c_size_t, c.POINTER(w.HANDLE)]
        pdh.PdhCollectQueryData.argtypes = pdh.PdhCloseQuery.argtypes = [w.HANDLE]
        read = pdh.PdhGetFormattedCounterArrayW
        read.argtypes = [w.HANDLE, w.DWORD, w.LPDWORD, w.LPDWORD, c.c_void_p]
        read.restype = w.DWORD
        query, counter = w.HANDLE(), w.HANDLE()
        if pdh.PdhOpenQueryW(None, 0, c.byref(query)):
            return None
        try:
            path = r"\GPU Process Memory(*)\Dedicated Usage"
            if pdh.PdhAddEnglishCounterW(query, path, 0, c.byref(counter)) or pdh.PdhCollectQueryData(query):
                return None
            size, count = w.DWORD(), w.DWORD()
            # PDH_FMT_LARGE | PDH_FMT_NOSCALE，按原始字节数读取。
            args = counter, 0x1400, c.byref(size), c.byref(count)
            if read(*args, None) != 0x800007D2:  # PDH_MORE_DATA
                return None
            buffer = c.create_string_buffer(size.value)
            if read(*args, buffer):
                return None
            items = (Item * count.value).from_buffer(buffer)
            prefix = f"pid_{pid}_"
            usage = [item.counter.value for item in items
                     if item.name and item.name.startswith(prefix) and item.counter.status in (0, 1)]
            return round(sum(usage) / 2**20, 1) if usage else None
        finally:
            pdh.PdhCloseQuery(query)
    except (AttributeError, OSError):
        return None


def worker(device):
    sys.path.insert(0, str(ROOT / "core/matting/workers"))
    from ben3_worker import _infer_one, _load_model
    from pixelflow_device import device_meta

    def reply(event, **data):
        if device == "cuda":
            import torch
            torch.cuda.synchronize()
            data["allocated_mib"] = round(torch.cuda.max_memory_allocated() / 2**20, 1)
            data["reserved_mib"] = round(torch.cuda.max_memory_reserved() / 2**20, 1)
        print(json.dumps(dict(event=event, pid=os.getpid(), **data)), flush=True)

    with redirect_stdout(sys.stderr):
        model, selected = _load_model(None, str(WEIGHTS), device)
    reply("ready", **device_meta(selected))
    for line in sys.stdin:
        request = json.loads(line)
        with redirect_stdout(sys.stderr):
            result = _infer_one(model, request["input"], request["output"], False, return_mask=True)
        reply("mask", **result)


def measure(device, samples):
    import subprocess
    from time import perf_counter

    from PIL import Image
    from memory_usage import peak_mib
    from core.matting.inference import _creationflags, _worker_env

    env = _worker_env("ben3", device)
    cmd = [str(PYTHON), "-B", "-X", "utf8", str(Path(__file__).resolve()), "--worker", device]
    row = {"imports": env["PF_MATTING_IMPORTS"]}

    def receive(stage, start):
        line = process.stdout.readline()
        row[f"{stage}_s"] = round(perf_counter() - start, 6)
        if not line:
            raise RuntimeError(f"BEN3 未返回 {stage} 结果")
        result = json.loads(line)
        row[f"{stage}_peak_mib"] = peak_mib(result["pid"])
        # 应答后、下一请求前的常驻值。allocated/reserved 才是 PyTorch 分配器的历史峰值。
        row[f"{stage}_dedicated_mib"] = dedicated_gpu_mib(result["pid"])
        for key in ("allocated_mib", "reserved_mib"):
            if key in result:
                row[f"{stage}_{key}"] = result[key]
        return result

    start = perf_counter()
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                          text=True, encoding="utf-8", creationflags=_creationflags()) as process:
        ready = receive("ready", start)
        if ready["event"] != "ready" or ready["device"] != device:
            raise RuntimeError(ready)
        row["pid"] = ready["pid"]
        for stage, name in samples:
            src, dst = OUT / f"{name}.png", OUT / f"{name}.{device}.png"
            request = json.dumps(dict(input=str(src), output=str(dst)))
            start = perf_counter()
            print(request, file=process.stdin, flush=True)
            result = receive(stage, start)
            if result.get("event") != "mask" or result.get("output_kind") != "mask" or not result.get("ok"):
                raise RuntimeError(result)
            with Image.open(src) as image, Image.open(dst) as mask:
                if mask.mode != "L" or mask.size != image.size:
                    raise ValueError(f"输出蒙版格式错误 {dst}")
                mask.verify()
    if process.returncode:
        raise RuntimeError(f"BEN3 退出码 {process.returncode}")
    return row


def main():
    import argparse
    from statistics import median
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), nargs="+", default=["cpu", "cuda"])
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    results = {device: [] for device in args.device}
    for index in range(3):
        samples = [("first", "sample1"), ("second", "sample2")]
        for device, rows in results.items():
            row = measure(device, samples)
            print(device, index + 1, row, flush=True)
            rows.append(row)
            (OUT / "baseline.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    for device, rows in results.items():
        print(device, "median (s)", {k: median(r[k] for r in rows)
                                     for k in ("ready_s", "first_s", "second_s")})


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2])
    else:
        main()
