"""离线对照 BEN3 单图一候选、三候选保持原选项、三候选智能复核的耗时与 Alpha。"""
import argparse
import io
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/acceptance/steady"
sys.path.insert(0, str(ROOT))

CASES = ("one", "three_keep", "three_review")
ORDERS = [(0, 1, 2), (2, 1, 0), (1, 2, 0), (0, 2, 1), (2, 0, 1), (1, 0, 2)]


def png(im, **opts):
    stream = io.BytesIO()
    im.save(stream, format="PNG", **opts)
    stream.seek(0)
    return stream


def compare(a, b):
    import numpy as np

    absolute = np.abs(a.astype(np.int16) - b.astype(np.int16))
    count = int(np.count_nonzero(absolute))
    return dict(equal=count == 0, different_pixels=count, pixels=int(a.size),
                different_pct=round(count * 100 / a.size, 6), mae=round(float(absolute.mean()), 6),
                max_abs=int(absolute.max()), changed_at_128=int(np.count_nonzero((a >= 128) != (b >= 128))))


def run(device, rounds, warm_rounds):
    import numpy as np
    import torch
    from PIL import Image
    from core.matting.workers import ben3_worker as worker, pixelflow_ben3 as fast
    from core.matting.smart import prepare_smart, finish_smart
    from tools.acceptance.smart_matting import samples

    model, actual = worker._load_model(None, str(ROOT / "models/matting/ben3/ben3.safetensors"), device)
    if actual != device or not fast.supported(model):
        raise RuntimeError("当前设备或 BEN3 版本与四层特征优化路径不匹配")
    cuda = device == "cuda"
    record = dict(device=device, dtype=str(model.fp), threads=torch.get_num_threads(),
                  warmups_per_case=warm_rounds, rounds_per_case=rounds, samples=[])
    if cuda:
        record["gpu"] = torch.cuda.get_device_name()

    def sync():
        if cuda:
            torch.cuda.synchronize()

    for name, source, *_ in samples():
        if name not in ("实心相框", "真实镂空"):
            continue
        # 三条路径共用同一份智能预处理、证据图和输入 PNG。
        plan = prepare_smart(source)
        if not plan.guide or max(plan.image.size) > 1024:
            raise ValueError(f"{name} 未产生引导图或需要额外预缩放")
        src = png(plan.image, compress_level=1).getvalue()
        guide = png(plan.guide.mask).getvalue()
        original = fast.predict_guided
        heads = model.model.seg_head.mask_head.mask_heads
        refs = {}
        timing = {case: [] for case in CASES}
        row = dict(name=name, original_size=source.size, input_size=plan.image.size,
                   guide_size=plan.guide.mask.size, order=[], seconds=timing)
        record["samples"].append(row)

        def capture(*args):
            candidates, scores = original(*args)
            refs["scores"] = scores[0].tolist()
            index = int(scores[0].argmax().item())
            refs["top"] = model._postprocess_one(candidates[0, index:index+1], plan.image.size[::-1])
            return candidates, scores

        def request(case, initial=False):
            # 两条保留原选项的路径在同一输出层注册钩子。只有 three_keep 多算另外两个
            # 蒙版和 sigmoid，沿用相同的自动混合精度、共享特征、评分及后处理。
            extra = []
            if cuda and case == "three_keep":
                start, end = (torch.cuda.Event(enable_timing=True) for _ in range(2))

            def hook(layer, args, result):
                if case == "three_keep":
                    if cuda:
                        start.record()
                    t0 = perf_counter()
                    others = [head(args[0]).sigmoid() for head in heads if head is not layer]
                    elapsed = perf_counter() - t0
                    if cuda:
                        end.record()
                    if len(others) != 2:
                        raise ValueError("BEN3 额外候选数不符")
                    extra.append(elapsed)
                else:
                    extra.append(0.)

            decisions = [{}]
            sync()
            with ExitStack() as stack:
                if initial:
                    stack.enter_context(patch.object(fast, "predict_guided", capture))
                if case != "three_review":
                    stack.enter_context(heads[row["native"]].register_forward_hook(hook))
                t0 = perf_counter()
                with Image.open(io.BytesIO(src)) as opened:
                    image = worker._prepare_rgb(opened)
                t1 = perf_counter()
                if case == "three_review":
                    mask = worker._guided_masks(model, [image], [{"guide": io.BytesIO(guide)}],
                                                decisions, fast=True)[0]
                else:
                    mask = fast.predict_one(model, image, None)
                sync()
                t2 = perf_counter()
                encoded = png(Image.fromarray(mask), compress_level=1)
                t3 = perf_counter()
            if case != "three_review":
                if len(extra) != 1:
                    raise ValueError(f"{name} 未恰好执行一次最高分分支")
                decisions[0] = dict(native=row["native"], chosen=row["native"])
            decision = decisions[0]
            if initial:
                row.update(native=decision["native"], chosen=decision["chosen"], scores=refs["scores"])
                if not np.isfinite(row["scores"]).all() or row["native"] != int(np.argmax(row["scores"])):
                    raise ValueError(f"{name} 评分或原生最高分选项无效")
                if (row["native"] != row["chosen"]) != (name == "实心相框"):
                    raise ValueError(f"{name} 引导复核结果与验收样本预期不符")
            else:
                expected = row["chosen" if case == "three_review" else "native"]
                if decision["native"] != row["native"] or decision["chosen"] != expected:
                    raise ValueError(f"{name} {case} 候选选择发生变化")
            # 计时结束后再把蒙版映射回原图，比较使用相同智能后处理的最终 Alpha。
            plan.guide.record(decision)
            prediction = plan.image.convert("RGBA")
            with Image.open(encoded) as alpha:
                prediction.putalpha(alpha)

            def retry():
                raise ValueError(f"{name} {case} 触发重新推理，无法进行单次推理对照")

            final = np.asarray(finish_smart(source, prediction, plan, {}, retry).getchannel("A")).copy()
            if case not in refs:
                refs[case] = mask.copy(), final
            elif not np.array_equal(mask, refs[case][0]) or not np.array_equal(final, refs[case][1]):
                raise ValueError(f"{name} {case} 重复推理像素不一致")
            if case != "three_review" and not np.array_equal(refs["top"], mask):
                raise ValueError(f"{name} {case} 与原生三候选最高分 Alpha 不一致")
            value = {"model_s": round(t2-t1, 7), "worker_s": round(t3-t0, 7)}
            if case == "three_keep":
                value["two_extra_heads_s"] = round(start.elapsed_time(end) / 1000 if cuda else extra[0], 7)
            return value

        for w in range(warm_rounds):
            for case in ("three_review", "one", "three_keep"):
                request(case, initial=(w == 0 and case == "three_review"))
        row["one_vs_native_three_head_top"] = compare(refs["one"][0], refs["top"])
        for other in CASES[1:]:
            row["one_vs_" + other] = {k: compare(a, b) for k, a, b in
                                      zip(("worker_alpha", "final_alpha"), refs["one"], refs[other])}
        print(device, name, row["native"], row["chosen"], row["one_vs_three_review"], flush=True)
        for r in range(rounds):
            order = [CASES[i] for i in ORDERS[r % len(ORDERS)]]
            row["order"].append(order)
            for case in order:
                timing[case].append(request(case))
            print(device, name, r + 1, [timing[c][-1]["worker_s"] for c in CASES], flush=True)
        row["median_s"] = {case: {k: round(median(v[k] for v in values), 7) for k in values[0]}
                           for case, values in timing.items()}
        row["extra_vs_one_pct"] = {
            case: {k: round(100 * (row["median_s"][case][k] / row["median_s"]["one"][k] - 1), 3)
                   for k in ("model_s", "worker_s")} for case in CASES[1:]}
        print(device, name, row["median_s"], row["extra_vs_one_pct"], flush=True)
    if len(record["samples"]) != 2:
        raise ValueError("缺少实心相框或真实镂空合成样本")
    return record


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--rounds", type=int, help="每种路径的计时轮数，CPU 默认 4，CUDA 默认 12")
    parser.add_argument("--warmups", type=int, help="每种路径的预热轮数，CPU 默认 1，CUDA 默认 2")
    args = parser.parse_args(argv)
    if args.rounds is None:
        args.rounds = 4 if args.device == "cpu" else 12
    if args.warmups is None:
        args.warmups = 1 if args.device == "cpu" else 2
    if args.rounds < 1 or args.warmups < 1:
        parser.error("计时和预热轮数均须至少为 1")
    return args


def main():
    args = parse_args()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    if args.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    import torch
    from core.matting.telemetry import hardware_info

    report = dict(hardware=hardware_info(), torch=str(torch.__version__), protocol={
        "one": "自动取评分最高的候选，只执行相应的蒙版分支。",
        "three_keep": "在 one 路径中额外计算另外两个蒙版和 sigmoid，保持原选项。",
        "three_review": "复用四层特征，执行完整三候选解码和智能引导复核。",
        "model_s": "从张量准备到选图、恢复输出尺寸。如启用引导，包含读取证据图。",
        "worker_s": "另含内存 PNG 解码及蒙版编码，不含磁盘、进程通信、加载及智能前后处理。",
        "two_extra_heads_s": "仅计时额外两个蒙版分支，CUDA 使用事件，CPU 使用单调时钟。",
        "alpha": "8 位 Alpha，final_alpha 表示原尺寸图经相同 finish_smart 后的结果。",
    }, devices=[run(args.device, args.rounds, args.warmups)])
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"ben3-branches-{args.device}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
