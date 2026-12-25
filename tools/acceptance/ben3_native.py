"""测独立 Rust BEN3 进程。性能用 PNG 完整请求，候选张量另存后逐项对照。"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter

import numpy as np
from PIL import Image

from ben3_baseline import OUT, ROOT, dedicated_gpu_mib
from memory_usage import peak_mib


def compare(name, output, device):
    def error(tag, reference):
        actual = np.fromfile(output.with_suffix(f".{tag}.f32"), "<f4")
        expected = np.fromfile(OUT / f"{reference}.{tag}.f32", "<f4")
        if (not actual.size or actual.size != expected.size
                or not np.isfinite(actual).all() or not np.isfinite(expected).all()):
            raise ValueError(f"{tag} 尺寸或数值异常")
        return np.abs(actual - expected)

    ref = f"{name}.{device}"
    inputs = error("input", name)
    masks = error("masks", ref).reshape(3, 1024, 1024)
    scores = error("scores", ref)
    with Image.open(OUT / f"{ref}.png") as old, Image.open(output) as new:
        if new.size != old.size or new.mode != "L":
            raise ValueError("蒙版未还原到原图尺寸或不是单通道")
        alpha = np.abs(np.asarray(old, dtype=np.int16) - np.asarray(new, dtype=np.int16))
    return dict(input_different=int(np.count_nonzero(inputs)), input_max=float(inputs.max()),
                candidates=[dict(max=float(m.max()), mean=float(m.mean()),
                                 over_1_255=int(np.count_nonzero(m > 1/255))) for m in masks],
                scores_max=float(scores.max()), alpha_max=int(alpha.max()), alpha_mean=float(alpha.mean()),
                alpha_changed=int(np.count_nonzero(alpha)), pixels=alpha.size)


def measure(exe, graph, device, folder, samples, *, dump=False, tf32=False):
    lib = OUT / ("deps" if device == "cpu" else "gpu") / "onnxruntime/capi"
    cuda = ROOT / "runtime/envs/ben3/.venv/Lib/site-packages/torch/lib"
    env = os.environ.copy()
    # CUDA 测试复用本机已有的运行库。Rust 进程不导入 PyTorch。
    paths = [lib, cuda] if device == "cuda" else [lib]
    env["PATH"] = os.pathsep.join([*map(str, paths), env["PATH"]])
    row = {}

    def exchange(stage, request=None):
        stamp = perf_counter()
        if request is not None:
            print(json.dumps(request), file=proc.stdin, flush=True)
        line = proc.stdout.readline()
        elapsed = perf_counter() - (stamp if request is not None else start)
        if not line:
            raise RuntimeError(f"{device} 在 {stage} 阶段中止，请核对运行库与模型")
        reply = json.loads(line)
        if not reply.get("ok"):
            raise RuntimeError(reply)
        if stage:
            row[f"{stage}_s"] = round(elapsed, 6)
            row[f"{stage}_peak_mib"] = peak_mib(proc.pid)
            if device == "cuda":
                row[f"{stage}_dedicated_mib"] = dedicated_gpu_mib(proc.pid)
        return reply

    command = [exe, lib/"onnxruntime.dll", graph, device]
    if tf32:
        command.append("--allow-tf32")
    start = perf_counter()
    with subprocess.Popen(command, cwd=folder, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        ready = exchange("ready")
        if ready["event"] != "ready" or ready["device"] != device or ready["tf32"] != tf32:
            raise ValueError(ready)
        row["session_s"] = ready["session_s"]
        for stage, name in samples:
            output = folder / f"{name}.{device}.png"
            request = dict(cmd="infer", input=str(OUT/f"{name}.png"), output=str(output), dump=dump)
            reply = exchange(stage, request)
            reference = json.loads((OUT/"samples.json").read_text(encoding="utf-8"))[name][device]
            if dump:
                row[name] = {**compare(name, output, device), "choice":reply["choice"],
                             "reference_choice": reference["choice"], "scores":reply["scores"]}
            if reply["choice"] != reference["choice"]:
                raise ValueError(f"{device} 的 {name} 首选候选发生变化")
        if exchange(None, {"cmd":"ping"})["event"] != "pong":
            raise RuntimeError("进程未就绪")
        if exchange(None, {"cmd":"shutdown"})["event"] != "bye":
            raise RuntimeError("未确认释放")
    if proc.returncode:
        raise RuntimeError(f"独立进程退出码 {proc.returncode}")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=OUT/"pixelflow-inference.exe")
    parser.add_argument("--graph", type=Path, default=OUT/"ben3.onnx")
    parser.add_argument("--device", choices=("cpu", "cuda"), nargs="+", default=["cpu", "cuda"])
    parser.add_argument("--allow-tf32", action="store_true", help="单独验证 CUDA 默认可选的 TF32 路径")
    args = parser.parse_args()
    if args.allow_tf32 and args.device != ["cuda"]:
        parser.error("--allow-tf32 需要 --device cuda")
    exe, graph = args.exe.resolve(strict=True), args.graph.resolve(strict=True)
    baseline = json.loads((OUT/"baseline.json").read_text(encoding="utf-8"))
    results = {"graph":graph.name, "allow_tf32":args.allow_tf32, "runs":{}, "checks":{}, "summary":{}}
    prefix = "native" if graph.name == "ben3.onnx" else graph.stem
    target = OUT / (prefix + ("-tf32" if args.allow_tf32 else "") + "-results.json")
    samples = [("first", "sample1"), ("second", "sample2")]
    for i in range(3):
        for device in args.device:
            with tempfile.TemporaryDirectory(dir=OUT) as folder:
                row = measure(exe, graph, device, Path(folder), samples, tf32=args.allow_tf32)
            results["runs"].setdefault(device, []).append(row)
            print(device, i+1, row, flush=True)
    for device in args.device:
        def timings(rows):
            stats = {key: median(r[key] for r in rows) for key in ("ready_s", "first_s", "second_s")}
            stats["start_to_mask_s"] = median(r["ready_s"] + r["first_s"] for r in rows)
            return stats

        before, after = timings(baseline[device]), timings(results["runs"][device])
        results["summary"][device] = dict(torch=before, native=after,
            reduction_pct=round((1 - after["ready_s"] / before["ready_s"]) * 100, 1))
        with tempfile.TemporaryDirectory(dir=OUT) as temp:
            check = measure(exe, graph, device, Path(temp), samples, dump=True, tf32=args.allow_tf32)
            results["checks"][device] = {n:check[n] for _, n in samples}
        print(device, results["summary"][device], results["checks"][device], flush=True)
    target.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    for device, checks in results["checks"].items():
        for name, row in checks.items():
            if row["input_different"]:
                raise RuntimeError(f"{device} 的 {name} 预处理与固定样本不一致，请查看 {target}")
    for name, row in results["checks"].get("cpu", {}).items():
        if row["scores_max"] > 1e-3 or any(m["over_1_255"] for m in row["candidates"]):
            raise RuntimeError(f"CPU 候选精度对照失败 {name}，请查看 {target}")


if __name__ == "__main__":
    main()
