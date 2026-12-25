"""离线测量从加载请求到模型就绪的时间。每次启动新引擎，不导入图片。"""
import argparse
import json
import shutil
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

from matting_session import ROOT, Client, prepare_model


def measure(home, model, device, weights):
    client = Client(None, home)
    try:
        client.call("runtime.update", patch={model: weights, "model": model, "device": device})
        assert not client.call("runtime.monitor")["session"]
        timings = {}
        for stage in ("cold", "resident"):
            start = perf_counter()
            state = client.call("runtime.matting", action="load", model=model)
            timings[stage] = round(perf_counter() - start, 4)
            assert not state["error"] and state["session"]["model"] == model, state
            assert state["session"]["device"] == device, state
        settings = client.call("runtime.get")["settings"]
        client.call("runtime.update", patch={"mirror": "" if settings["mirror"] else "https://pypi.org/simple"})
        assert client.call("runtime.monitor")["session"] == state["session"]
        result = client.call("runtime.matting", action="release", model=model)
        assert not result["session"] and not result["error"], result
        return timings
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=["ben3", "ben2"], default="ben3")
    parser.add_argument("--device", choices=["cpu", "cuda"], nargs="+", default=["cpu", "cuda"])
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat 至少为 1")
    folder = ROOT / "build/acceptance"
    folder.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix=f"{args.model}-load-", dir=folder))
    print(home, flush=True)
    workspace = home / "workspace"
    weights = prepare_model(workspace, args.model)
    # 复用本机已校验的依赖及其就绪记录，设置和运行数据只写入隔离目录。
    meta = Path("runtime/envs") / args.model / "env_meta.json"
    shutil.copyfile(ROOT / meta, workspace / meta)
    rows = {device: [] for device in args.device}
    for _ in range(args.repeat):
        for device, values in rows.items():
            result = measure(home, args.model, device, weights)
            values.append(result)
            print(args.model, device, result, flush=True)
            (home / "result.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    for device, values in rows.items():
        print(args.model, device, "median (s)", {k: median(row[k] for row in values) for k in values[0]})


if __name__ == "__main__":
    main()
