"""在隔离配置中隐藏 CUDA，检查 BEN2 强制模式、自动回退和恢复显卡后的实际推理。"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic, sleep
from unittest.mock import patch

from PIL import Image

from ben2 import ROOT, prepare, sample
from frozen import Client


def check_env(client, cuda):
    client.call("runtime.start", action="check_env", model="ben2")
    deadline = monotonic()+150
    while monotonic() < deadline:
        state = client.call("runtime.get")
        if state["job"]["status"] != "running":
            assert state["job"]["status"] == "completed", state["job"]
            assert set(state["models"]) == {"ben3", "ben2", "rmbg2"}
            assert state["models"]["ben2"]["cuda"] is cuda, state["models"]
            return
        sleep(.2)
    raise TimeoutError("BEN2 环境复检超时")


def check(exe, home, src, cuda):
    started = monotonic()
    device = "cuda" if cuda else "cpu"
    client = Client(exe, home)
    call = client.call
    evidence = {}
    try:
        weights = ROOT/"models/matting/ben2"
        if not cuda:
            call("runtime.update", patch={"ben2":str(weights), "device":"cuda"})
        else:
            info = call("runtime.get")
            assert info["settings"]["device"] == "auto" and info["settings"]["ben2"] == str(weights)
        check_env(client, cuda)
        row, = call("import.add",paths=[str(src)])["entries"]
        params = dict(feature_id="transparent_image",schema_version=1,options={
            "enable_matting":True, "enable_layout":False, "enable_trim":False, "matting_model":"ben2"})
        draft = dict(entry_id=row["entry_id"], source_version=row["source_version"], revision=1,
                     viewport={"max_size":900}, purpose="draft", **params)
        output = dict(entry_ids=[row["entry_id"]],policy={"mode":"custom","root_dir":str(home/device)},**params)
        if not cuda:
            for method, request in (("preview.request",draft), ("output.plan",output)):
                error = call(method, expect_error=True, **request)["message"]
                assert "CUDA" in error, error
                evidence[method] = error
            assert not (home/device).exists()
            call("runtime.update", patch={"device":"auto"})
        view = call("preview.request",**draft)
        evidence["preview"] = view["details"]["matting_device"]
        assert evidence["preview"].startswith(device), evidence
        plan = call("output.plan",**output)
        job, = client.job("batch.start","transparent_image",plan_id=plan["plan_id"])
        call("result.open", **job)
        success, = [e for e in call("job.replay",job_id=job["job_id"])["events"] if e["type"]=="succeeded"]
        result = success["payload"]
        evidence["batch"] = result["details"]["matting_device"]
        assert evidence["batch"].startswith(device), evidence
        with Image.open(result["path"]) as image:
            low,high = image.getchannel("A").getextrema()
            assert low < 32 and high > 200
            evidence["alpha"] = [low,high]
        evidence["seconds"] = round(monotonic()-started,2)
        print(device, evidence,flush=True)
        return evidence
    finally:
        client.close()


def main():
    args = argparse.ArgumentParser()
    args.add_argument("engine",type=Path,nargs="?")
    args.add_argument("--cpu-only",action="store_true")
    opts = args.parse_args()
    exe = opts.engine.resolve() if opts.engine else None
    folder = ROOT/"build/acceptance"
    folder.mkdir(parents=True,exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="ben2-device-",dir=folder)).resolve()
    print(home,flush=True)
    prepare(home/"workspace",sys.executable,ROOT/"runtime/envs/ben2/.venv/Lib/site-packages",ROOT/"models/matting/ben2")
    src = sample(home)
    with patch.dict(os.environ,CUDA_VISIBLE_DEVICES="-1"):
        evidence = {"cpu":check(exe,home,src,False)}
    if not opts.cpu_only:
        evidence["cuda"] = check(exe,home,src,True)
    (home/"result.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf8")


if __name__=="__main__":
    main()
