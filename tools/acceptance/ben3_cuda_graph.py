"""单独评估 BEN3 三候选 CUDA Graph。只做开发对照，不改正式推理的内存和设备策略。"""
import json
import os
from statistics import median
from time import perf_counter

from ben3_steady import OUT, ROOT, fixture


def compare(torch, model):
    import numpy as np

    inputs = [model._rgb_arrays_to_tensor([np.asarray(fixture(name))]).to("cuda")
              for name in ("真实镂空", "两件商品")]
    static = torch.empty_like(inputs[0])
    stream = torch.cuda.Stream()
    stream.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(stream), torch.inference_mode():
        # 保留同一份设备输入。先触发惰性初始化，再比较捕获期间及回放时的额外显存。
        for i in range(3):
            static.copy_(inputs[i % 2])
            model.predict_hypotheses(static)
        stream.synchronize()
        torch.cuda.reset_peak_memory_stats()
        model.predict_hypotheses(static)
        stream.synchronize()
        peak = torch.cuda.max_memory_allocated()
        before = torch.cuda.memory_allocated()
        graph = torch.cuda.CUDAGraph()
        start = perf_counter()
        with torch.cuda.graph(graph, stream=stream):
            captured = model.predict_hypotheses(static)
        graph.replay()
        stream.synchronize()
        setup = perf_counter() - start
        resident = torch.cuda.memory_allocated() - before
        timings = {"eager": [], "graph": []}
        for i in range(6):
            static.copy_(inputs[i % 2])
            stream.synchronize()
            for label in (("eager", "graph") if i % 2 == 0 else ("graph", "eager")):
                start = perf_counter()
                if label == "eager":
                    original = model.predict_hypotheses(static)
                else:
                    graph.replay()
                stream.synchronize()
                timings[label].append(round(perf_counter() - start, 6))
            if not all(torch.equal(a, b) for a, b in zip(original, captured, strict=True)):
                raise ValueError("回放的候选蒙版或评分与原版不一致")
            del original
    return dict(seconds=timings, median_s={k: median(t) for k, t in timings.items()},
                setup_s=round(setup, 6), original_peak_mib=round(peak / 2**20, 1),
                extra_resident_mib=round(resident / 2**20, 1), candidates_and_scores_equal=True)


def main():
    os.environ["HF_HUB_OFFLINE"] = "1"
    import ben3_worker
    import torch
    model, _ = ben3_worker._load_model(None, str(ROOT / "models/matting/ben3/ben3.safetensors"), "cuda")
    report = compare(torch, model)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ben3-graph.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
