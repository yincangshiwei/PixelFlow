"""隔离候选复核的影响。三路共用同一智能预处理、四层编码器及最终 Alpha 修正。"""
import argparse
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from ben3_guided import ROOT, OUT
from smart_matting import samples, measure


def compare(model, folder):
    import numpy as np
    from PIL import Image
    from core.matting.smart import finish_smart, prepare_smart
    from core.matting.workers import ben3_worker as worker

    src, dst = folder / "input.png", folder / "alpha.png"
    if not worker.pixelflow_ben3.supported(model):
        raise RuntimeError("模型没有命中 BEN3 单图优化路径")

    def infer(source, mode):
        plan = prepare_smart(source)
        plan.image.save(src)
        guide = plan.guide.save(src) if mode != "one" else None
        choose = worker._choose_mask if mode == "review" else lambda masks, scores, proof, native: native
        with patch.object(worker, "_choose_mask", choose):
            result = worker._infer_one(model, src, dst, False, return_mask=True, guide=guide)
        if guide:
            plan.guide.record(result)
        with Image.open(dst) as image:
            mask = image.copy()
        predicted = plan.image.convert("RGBA")
        predicted.putalpha(mask)

        def retry():
            raise AssertionError("样本触发原图重试，不能用于单次候选比较")

        final = finish_smart(source, predicted, plan, {}, retry).getchannel("A")
        return mask, final, result

    rows = {}
    for name, source, truth, regions in samples():
        if not prepare_smart(source).guide:
            continue
        single, first, _ = infer(source, "one")
        highest, control, scores = infer(source, "highest")
        _, reviewed, choice = infer(source, "review")
        if (single.tobytes() != highest.tobytes() or first.tobytes() != control.tobytes()
                or scores["native"] != choice["native"]):
            raise AssertionError(f"{name} 单分支与三分支最高分结果不一致")

        def accuracy(alpha):
            data = measure(alpha, truth, regions)
            pred, label = np.asarray(alpha) >= 128, np.asarray(truth) >= 128
            data["iou_pct"] = round(100 * (pred & label).sum() / (pred | label).sum(), 4)
            return data

        rows[name] = dict(native=choice["native"], chosen=choice["chosen"],
                          changed_pixels=int((np.asarray(first) != np.asarray(reviewed)).sum()),
                          highest=accuracy(first), review=accuracy(reviewed))
        print(name, rows[name], flush=True)
    if not rows:
        raise RuntimeError("没有产生引导图的样本")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    if args.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    from core.matting.workers import ben3_worker
    model, actual = ben3_worker._load_model(None, str(ROOT / "models/matting/ben3/ben3.safetensors"), args.device)
    if actual != args.device:
        raise RuntimeError("实际设备与指定设备不同")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        rows = compare(model, Path(tmp))
    (OUT / f"ben3-selection-{actual}.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
