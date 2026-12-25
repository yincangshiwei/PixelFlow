"""BEN3 单图、常驻会话的 FP32 CPU 对照。只做研发验证，不改变工作台后端。

先按 native/inference/README.md 用 ben3_export.py 生成单精度模型及参考张量，
用 ben3_baseline.py --device cpu 生成参考蒙版。使用 BEN3 的 Python 运行本文件。
可选 --openvino 从独立的 build/acceptance/ben3-ort/ov 读取 OpenVINO。
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/acceptance/ben3-ort"
ORIGINAL = OUT / "ben3.onnx"
FUSED = OUT / "ben3-cpu-fp32-mha-gap.onnx"
SHAPE = (1, 3, 1024, 1024)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def publish(path, target):
    if target.exists():
        if digest(path) != digest(target):
            raise ValueError(f"已有不同版本的融合图，请先单独备份并移走 {target}")
    elif os.name == "nt":
        # Windows 的 rename 拒绝覆盖已有文件，POSIX 用同卷硬链接保证不覆盖。
        path.rename(target)
    else:
        target.hardlink_to(path)


def prepare():
    if __package__:
        from .ben3_fp16 import fuse, onnx
    else:
        from ben3_fp16 import fuse, onnx

    # 只允许该项目的单精度原图。结构变化时拒绝复用旧文件。
    onnx.checker.check_model(str(ORIGINAL), full_check=True)
    model = onnx.load(ORIGINAL)
    fuse(model, dtype=onnx.TensorProto.FLOAT)
    with TemporaryDirectory(prefix="cpu-export-", dir=OUT) as folder:
        path = Path(folder) / FUSED.name
        onnx.save(model, path)
        onnx.checker.check_model(str(path), full_check=True)
        publish(path, FUSED)


def runtime(engine, threads):
    if engine == "openvino":
        import openvino as ov

        # 使用标准 ONNX 图，避免把 ONNX Runtime 专有融合算子交给其他引擎。
        model = ov.Core().compile_model(str(ORIGINAL), "CPU", {
            "INFERENCE_PRECISION_HINT": ov.Type.f32, "EXECUTION_MODE_HINT": "ACCURACY",
            "PERFORMANCE_HINT": "LATENCY", "NUM_STREAMS": 1,
        })
        if model.get_property("INFERENCE_PRECISION_HINT") != ov.Type.f32:
            raise RuntimeError("OpenVINO 未启用 FP32")
        infer = model.create_infer_request()

        def run(x):
            result = infer.infer({"input": x}, share_inputs=True)
            return result["masks"], result["scores"]

        return run, ov.__version__, int(model.get_property("INFERENCE_NUM_THREADS"))

    sys.path.insert(0, str(OUT / "deps"))
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.intra_op_num_threads = threads
    session = ort.InferenceSession(str(FUSED if engine == "fused" else ORIGINAL),
                                   sess_options=options, providers=["CPUExecutionProvider"])
    return lambda x: session.run(["masks", "scores"], {"input": x}), ort.__version__, threads


def validate(masks, scores):
    for data, shape in ((masks, SHAPE), (scores, (1, 3))):
        if data.shape != shape or data.dtype != np.float32 or not np.isfinite(data).all():
            raise ValueError("候选或评分的形状、类型或数值异常")
    if masks.min() < 0 or masks.max() > 1:
        raise ValueError("候选概率超出范围")


def compare(sample, masks, scores):
    from PIL import Image
    import torch

    reference = np.fromfile(OUT / f"{sample}.cpu.masks.f32", "<f4").reshape(SHAPE)
    original_scores = np.fromfile(OUT / f"{sample}.cpu.scores.f32", "<f4").reshape(1, 3)
    validate(reference, original_scores)
    validate(masks, scores)
    with Image.open(OUT / f"{sample}.cpu.png") as image:
        if image.mode != "L":
            raise ValueError("需要原版 CPU 单通道蒙版")
        original = np.asarray(image, dtype=np.int16)

    # 与 BEN3._postprocess_one 使用相同的 FP32 双线性采样与 8 位取整顺序。
    def restore(data, index):
        x = torch.from_numpy(data[:, index:index + 1])
        y = torch.nn.functional.interpolate(x, size=original.shape, mode="bilinear", align_corners=False)
        return y[0, 0].clamp_(0, 1).mul_(255).round_().byte().numpy()

    picked, expected = int(scores.argmax()), int(original_scores.argmax())
    delta = np.abs(restore(masks, picked) - original)
    mask_error = np.abs(reference - masks)
    return dict(
        choice=picked, reference_choice=expected,
        scores_max=float(np.abs(scores - original_scores).max()),
        candidate_max=mask_error[0].max(axis=(1, 2)).tolist(),
        alpha_max=int(delta.max()), alpha_changed=int(np.count_nonzero(delta)), pixels=original.size,
        reference_alpha_changed=int(np.count_nonzero(restore(reference, expected) != original)),
        identical=bool(np.array_equal(reference, masks) and np.array_equal(scores, original_scores)
                       and not delta.any()),
    )


def measure(engine, threads, sample, rounds):
    if __package__:
        from .memory_usage import peak_mib
    else:
        from memory_usage import peak_mib

    x = np.fromfile(OUT / f"{sample}.input.f32", "<f4").reshape(SHAPE)
    if not np.isfinite(x).all():
        raise ValueError("样本输入无效")
    run, version, configured = runtime(engine, threads)
    times = []
    stable = True
    for index in range(rounds + 1):
        start = perf_counter()
        masks, scores = run(x)
        times.append(round(perf_counter() - start, 6))
        validate(masks, scores)
        if index == 0:
            first_masks, first_scores = masks.copy(), scores.copy()
        elif not np.array_equal(first_masks, masks) or not np.array_equal(first_scores, scores):
            stable = False
    # 在图像回采样和导入 PyTorch 前记录独立进程峰值。
    peak = peak_mib()
    return dict(engine=engine, version=version, numpy=np.__version__, threads=configured, warmup_s=times[0],
                times_s=times[1:], median_s=median(times[1:]), peak_mib=peak,
                stable=stable, quality=compare(sample, masks, scores))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", choices=("sample1", "sample2"), default="sample2")
    parser.add_argument("--threads", nargs="+", type=int, default=[8, 0], help="ORT 融合图线程数，0 为自动")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--openvino", action="store_true")
    parser.add_argument("--worker", choices=("original", "fused", "openvino"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.rounds < 1 or min(args.threads) < 0:
        parser.error("轮数须为正整数，线程数须为非负整数")
    if args.worker:
        print(json.dumps(measure(args.worker, args.threads[0], args.sample, args.rounds)))
        return
    prepare()
    plan = [("original", 8), *(("fused", n) for n in dict.fromkeys(args.threads))]
    if args.openvino:
        plan.append(("openvino", 0))
    results = dict(sample=args.sample, precision="FP32", original=digest(ORIGINAL), fused=digest(FUSED), runs=[])
    output = OUT / f"cpu-steady-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    try:
        for engine, threads in plan:
            cmd = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                   "--worker", engine, "--threads", str(threads), "--rounds", str(args.rounds),
                   "--sample", args.sample]
            # OpenVINO 有独立的 NumPy 版本约束。仅在试验子进程中使用独立目录。
            env = dict(os.environ, PYTHONNOUSERSITE="1")
            env["PYTHONPATH"] = str(OUT / ("ov" if engine == "openvino" else "deps"))
            row = json.loads(subprocess.check_output(cmd, cwd=ROOT, env=env))
            results["runs"].append(row)
            print(row, flush=True)
    finally:
        results["complete"] = len(results["runs"]) == len(plan)
        with output.open("x", encoding="utf-8") as stream:
            json.dump(results, stream, indent=2)
        print(output, flush=True)


if __name__ == "__main__":
    main()
