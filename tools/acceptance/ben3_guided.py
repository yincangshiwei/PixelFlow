"""在 BEN3 本机环境中对照智能引导单图的原生推理与四层特征推理。"""
import argparse
from contextlib import nullcontext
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
sys.path.insert(0, str(ROOT))


def measure(model, device, folder, rounds):
    import torch
    from PIL import Image
    from core.matting.smart import finish_smart, prepare_smart
    from core.matting.workers import ben3_worker as worker
    from tools.acceptance.smart_matting import samples

    fast = worker.pixelflow_ben3
    if not fast.supported(model):
        raise RuntimeError("当前模型未匹配单图优化，不能将回退结果计为提速")
    src, dst = folder / "input.png", folder / "alpha.png"

    def request(source, optimized):
        plan = prepare_smart(source)
        if not plan.guide:
            raise ValueError("对照样本没有产生引导图")
        plan.image.save(src)
        guide = plan.guide.save(src)
        # 只在基线禁用优化。两侧分别记录实际命中的网络出口，避免同一路径自比。
        route = nullcontext() if optimized else patch.object(fast, "supported", lambda _: False)
        owner, method = (fast, "predict_guided") if optimized else (model, "predict_hypotheses")
        predict = getattr(owner, method)
        outputs = []

        def capture(*args):
            outputs.append(predict(*args))
            return outputs[-1]

        with route, patch.object(owner, method, capture):
            if device == "cuda":
                torch.cuda.synchronize()
            start = perf_counter()
            decision = worker._infer_one(model, src, dst, False, return_mask=True, guide=guide)
            if device == "cuda":
                torch.cuda.synchronize()
            elapsed = perf_counter() - start

        if len(outputs) != 1:
            raise ValueError(f"{method} 实际调用 {len(outputs)} 次，应为 1 次")
        candidates, scores = outputs[0]
        if (candidates.shape != (1, 3, 1024, 1024) or scores.shape != (1, 3)
                or not torch.isfinite(candidates).all() or not torch.isfinite(scores).all()):
            raise ValueError("三候选或评分的形状、数值异常")
        plan.guide.record(decision)
        with Image.open(dst) as mask:
            if mask.mode != "L" or mask.size != plan.image.size:
                raise ValueError("推理蒙版尺寸或格式错误")
            mask_bytes = mask.tobytes()
            prediction = plan.image.convert("RGBA")
            prediction.putalpha(mask)

        def retry():
            raise ValueError("本次样本触发了普通推理回退，不能计为引导推理")

        result = finish_smart(source, prediction, plan, {}, retry)
        if result.size != source.size:
            raise ValueError("智能抠图未还原至原图尺寸")
        return round(elapsed, 6), candidates.cpu(), scores.cpu(), (
            plan.guide.native, plan.guide.chosen, mask_bytes, result.getchannel("A").tobytes())

    def equal(left, right):
        if not torch.equal(left[1], right[1]) or not torch.equal(left[2], right[2]):
            raise ValueError("候选概率图或评分存在差异")
        if left[3] != right[3]:
            raise ValueError("原选、改选、工作蒙版或最终 Alpha 存在差异")

    timed_name = "实心相框"
    timed = None
    report = dict(device=device, samples={}, timing_sample=timed_name)
    if device == "cuda":
        report["gpu"] = torch.cuda.get_device_name()
    for name, source, _, _ in samples():
        if name == timed_name:
            timed = source
        elif device == "cpu" or not prepare_smart(source).guide:
            continue
        reference = request(source, False)
        equal(reference, request(source, True))
        report["samples"][name] = dict(size=source.size, scores=reference[2][0].tolist(),
                                       native=reference[3][0], chosen=reference[3][1])
        print(device, name, "逐值一致", report["samples"][name], flush=True)
    if timed is None:
        raise ValueError("缺少计时样本")
    times = {"original": [], "optimized": []}
    for i in range(rounds):
        pair = []
        for optimized in ((False, True) if i % 2 == 0 else (True, False)):
            pair.append(request(timed, optimized))
            times["optimized" if optimized else "original"].append(pair[-1][0])
        equal(*pair)
        print(device, i+1, times, flush=True)
    medians = {label: median(values) for label, values in times.items()}
    report.update(seconds=times, median_s=medians,
                  reduction_pct=round(100 * (1 - medians["optimized"] / medians["original"]), 2))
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
    from core.matting.workers import ben3_worker
    weights = ROOT / "models/matting/ben3/ben3.safetensors"
    model, device = ben3_worker._load_model(None, str(weights), args.device)
    if device != args.device:
        raise RuntimeError("实际设备与指定设备不同")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        report = measure(model, device, Path(tmp), args.rounds)
    file = OUT / f"ben3-guided-{device}.json"
    file.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(report["median_s"], report["reduction_pct"], file)


if __name__ == "__main__":
    main()
