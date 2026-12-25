"""BEN2 / BEN3 共用的单次与常驻推理协议。在模型隔离环境中运行。"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import json
import sys
import traceback


if __package__:
    from .pixelflow_device import device_meta as _device_meta, is_oom as _is_oom, runtime_info, stage, worker_error
else:
    from pixelflow_device import device_meta as _device_meta, is_oom as _is_oom, runtime_info, stage, worker_error


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _prepare_rgb(img):
    from PIL import Image

    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    return img.convert("RGB")


def _serve(name, model, device, infer_one, infer_batch_masks):
    _emit({"ok": True, "event": "ready", **_device_meta(device), **runtime_info(device)})
    for raw in sys.stdin:
        if not raw.strip():
            continue
        try:
            req = json.loads(raw)
            if not isinstance(req, dict):
                raise ValueError("请求必须是 JSON 对象")
            cmd = str(req.get("cmd") or "").lower()
            if cmd in ("shutdown", "exit", "quit"):
                _emit({"ok": True, "event": "bye"})
                return 0
            if cmd == "ping":
                _emit({"ok": True, "event": "pong", **_device_meta(device)})
                continue
            # 候选只随本次请求传递，切回自动时不能复用前一张的选择。
            options = {}
            hypothesis = req.get("hypothesis")
            if hypothesis is not None:
                if name != "BEN3":
                    raise ValueError("仅 BEN3 支持选择候选蒙版")
                if type(hypothesis) is not int or hypothesis not in (0, 1, 2):
                    raise ValueError("BEN3 候选蒙版编号必须是 0、1 或 2")
                options["hypothesis"] = hypothesis
            if cmd == "infer_batch":
                items = req.get("items")
                if req.get("refine") or not req.get("return_mask", True):
                    raise ValueError("infer_batch 仅支持非精炼的遮罩输出")
                if not isinstance(items, list) or not items:
                    raise ValueError("infer_batch 需要非空 items")
                result = infer_batch_masks(model, device, items, **options)
            elif cmd == "infer":
                if not req.get("input") or not req.get("output"):
                    raise ValueError("infer 需要 input 与 output 路径")
                if name == "BEN3" and hypothesis is None and req.get("guide"):
                    options["guide"] = req["guide"]
                result = infer_one(model, str(req["input"]), str(req["output"]),
                                   bool(req.get("refine")), return_mask=bool(req.get("return_mask")),
                                   **options)
            else:
                raise ValueError(f"未知命令: {cmd or '(空)'}")
            stage("reply")
            _emit({**result, "device": device})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            _emit({"ok": False, "error": str(exc), "oom": _is_oom(exc)})
    return 0


def run_worker(name, load_model, infer_one, infer_batch_masks, argv=None) -> int:
    parser = argparse.ArgumentParser(description=f"{name} matting worker")
    parser.add_argument("--serve", action="store_true", help="常驻模式：stdin JSON 协议")
    parser.add_argument("--input", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument("--refine", action="store_true")
    if name == "BEN3":
        parser.add_argument("--hypothesis", type=int, choices=(0, 1, 2), help="单次推理的候选蒙版编号")
        parser.add_argument("--guide", help="单次自动推理的前景与背景证据图")
    parser.add_argument(
        "--return-mask",
        action="store_true",
        help="仅输出单通道 mask PNG（非 refine 时有效）",
    )
    parser.add_argument("--weights-dir", default="")
    parser.add_argument("--weights-file", default="")
    args = parser.parse_args(argv)
    options = {}
    if name == "BEN3" and (args.hypothesis is not None or args.guide):
        if args.serve:
            parser.error("常驻模式请随每条推理请求指定候选编号或引导图")
        if args.hypothesis is not None:
            options["hypothesis"] = args.hypothesis
        else:
            options["guide"] = args.guide

    if not args.serve and (not args.input or not args.output):
        parser.error("单次模式需要 --input 与 --output；批量请使用 --serve")
    try:
        stage("load_model")
        with redirect_stdout(sys.stderr):
            model, device = load_model(args.weights_dir or None, args.weights_file or None, args.device)
        if args.serve:
            return _serve(name, model, device, infer_one, infer_batch_masks)
        result = infer_one(model, args.input, args.output, args.refine, return_mask=args.return_mask,
                           **options)
        _emit({**result, **_device_meta(device)})
        return 0
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        error = worker_error(exc)
        if args.serve:
            error["event"] = "ready"
        _emit(error)
        return 1
