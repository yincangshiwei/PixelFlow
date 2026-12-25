"""在本地 BEN3 环境内对照单图推理。每种路径先预热，之后交替计时，任何差异都报错。"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/acceptance/steady"
sys.path.insert(0, str(ROOT / "core/matting/workers"))


def fixture(name):
    from PIL import ImageOps
    from smart_matting import samples

    sizes = {"真实镂空": (769, 1153), "两件商品": (1280, 853)}
    image = next(im for label, im, _, _ in samples() if label == name)
    return ImageOps.pad(image.convert("RGB"), sizes[name], color="white")


def measure(model, device, folder, rounds):
    import numpy as np
    from PIL import Image
    import ben3_worker as worker
    from memory_usage import peak_mib

    if not worker.pixelflow_ben3.supported(model):
        raise RuntimeError("当前环境未匹配 BEN3 优化路径，不能将回退结果计为提速")
    src, dest = folder / "input.png", folder / "mask.png"
    report = {"device": device, "samples": {}, "seconds": {"original": [], "selected": []}}

    def request(fast, hypothesis=None):
        # 两侧使用同一临时 PNG 压缩级别。计时不包含选路替换和测试结果回读。
        with patch.object(worker.pixelflow_ben3, "supported", lambda _: fast):
            start = perf_counter()
            worker._infer_one(model, src, dest, False, return_mask=True, hypothesis=hypothesis)
            seconds = perf_counter() - start
        with Image.open(dest) as image:
            if image.mode != "L":
                raise ValueError("输出必须为 8 位灰度蒙版")
            return round(seconds, 6), np.asarray(image)

    def equal(reference, result):
        if not np.array_equal(reference, result):
            diff = np.abs(reference.astype(np.int16) - result)
            raise ValueError(f"蒙版不一致，变化 {np.count_nonzero(diff)} 像素，最大差 {diff.max()}")

    fixture("真实镂空").save(src)
    _, warm = request(False)
    equal(warm, request(True)[1])
    for i in range(rounds):
        for fast in ((False, True) if i % 2 == 0 else (True, False)):
            seconds, image = request(fast)
            equal(warm, image)
            report["seconds"]["selected" if fast else "original"].append(seconds)
        print(device, i + 1, report["seconds"], flush=True)

    timings = {name: median(values) for name, values in report["seconds"].items()}
    report["median_s"] = timings
    report["reduction_pct"] = round(100 * (1 - timings["selected"] / timings["original"]), 1)

    # 评分、手选和自动选择单独核对，不把取回 CUDA 分数的时间算入推理。
    def verify(name, source, manual):
        source.save(src)
        scores = []

        def ranking(_module, _inputs, output):
            scores.append(output.detach().cpu().numpy().copy())

        with model.model.seg_head.classifier_head.register_forward_hook(ranking):
            original = request(False)[1]
            equal(original, request(True)[1])
        if original.shape != (source.height, source.width):
            raise ValueError(f"{name} 蒙版没有还原到原图尺寸")
        if len(scores) != 2 or not np.isfinite(scores).all() or not np.array_equal(*scores):
            raise ValueError(f"{name} 候选评分不一致")
        for index in manual:
            equal(request(False, index)[1], request(True, index)[1])
        report["samples"][name] = dict(size=source.size, native=int(scores[0].argmax()),
                                        scores=scores[0][0].tolist(), manual=list(manual))
        print(name, "逐像素通过", report["samples"][name], flush=True)

    verify("真实镂空", fixture("真实镂空"), range(3))
    verify("两件商品", fixture("两件商品"), ())
    if device == "cuda":
        from smart_matting import samples
        for name, source, _, _ in samples():
            if name not in report["samples"]:
                verify(name, source.convert("RGB"), ())
    report["process_peak_mib"] = peak_mib()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    if args.rounds < 2:
        parser.error("至少交替对照两轮")
    if args.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    os.environ["HF_HUB_OFFLINE"] = "1"
    import ben3_worker
    model, device = ben3_worker._load_model(None, str(ROOT / "models/matting/ben3/ben3.safetensors"), args.device)
    if device != args.device:
        raise RuntimeError("实际设备和指定设备不同")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        report = measure(model, device, Path(tmp), args.rounds)
    file = OUT / f"ben3-{device}.json"
    file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(report["median_s"], report["reduction_pct"], file)


if __name__ == "__main__":
    main()
