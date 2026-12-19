"""离线验收空工作台预热、设备状态、首张预览和资源释放。只写独立测试目录。"""
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from ben2 import ROOT, prepare, sample
from frozen import Client


def request(client, method, **params):
    key = uuid4().hex
    body = {"request_id": key, "protocol_version":1, "method":method, "params":params}
    client.child.stdin.write((json.dumps(body)+"\n").encode())
    client.child.stdin.flush()
    return key


def load(client, model):
    # 让资源查询与模型启动同时进行，验证无图时也能收到加载完成应答。
    start = monotonic()
    loading = request(client, "runtime.matting", action="load", model=model)
    evidence = {"model": model, "samples":[]}
    monitor = request(client, "runtime.monitor")
    with ThreadPoolExecutor(max_workers=1) as pool:
        while loading or monitor:
            read = pool.submit(client.read)
            while not read.done():
                try:
                    read.result(timeout=2)
                except TimeoutError:
                    if not monitor:
                        monitor = request(client, "runtime.monitor")
            packet = read.result()
            result = packet["result"]
            elapsed = round(monotonic()-start, 3)
            if packet["request_id"] == loading:
                assert not result["error"] and result["session"]["model"] == model, result
                evidence.update(loaded=elapsed, device=result["session"]["device"])
                loading = None
            else:
                assert packet["request_id"] == monitor
                evidence["samples"].append({"seconds":elapsed,**result})
                monitor = None
    return evidence


def verify_environment(client, model):
    client.call("runtime.start", action="check_env", model=model)
    deadline = monotonic()+120
    while monotonic() < deadline:
        state = client.call("runtime.get")
        if state["job"]["status"] != "running":
            assert state["job"]["status"] == "completed", state["job"]
            return
        sleep(.25)
    raise TimeoutError(model)


def prepare_model(workspace, model):
    weights = ROOT/"models/matting"/model
    libraries = ROOT/"runtime/envs"/model/".venv/Lib/site-packages"
    exe = prepare(workspace, sys.executable, libraries, weights, model)
    # 新版 PyTorch 将 CUDA 依赖单独安装到 nvidia 下。隔离测试解释器需显式注册这些目录。
    directories = sorted({str(path.parent) for path in (libraries/"nvidia").rglob("*.dll")})
    if directories:
        (exe.parents[1]/"Lib/site-packages/cuda_dirs.pth").write_text(
            f"import os; os._qa_dlls = [os.add_dll_directory(p) for p in {ascii(directories)}]; "
            f"os.environ['PATH'] = os.pathsep.join({ascii(directories)} + [os.environ['PATH']])\n",
            encoding="utf-8")
    return str(weights)


def main():
    folder = ROOT/"build/acceptance"
    folder.mkdir(parents=True,exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="matting-session-", dir=folder))
    models = ("ben3","ben2")
    print("QA",home,flush=True)
    paths = {model: prepare_model(home/"workspace", model) for model in models}
    client = Client(None,home)
    call = client.call
    try:
        call("runtime.visibility", hidden=False)
        call("runtime.update", patch=paths)
        for model in models:
            verify_environment(client,model)
        assert not call("runtime.monitor")["session"]
        evidence = {}
        for model in models:
            call("runtime.update", patch={"model":model})
            evidence[model] = row = load(client,model)
            print(model, "load", row["loaded"], row["device"], "samples", len(row["samples"]), flush=True)
            assert row["samples"] and row["samples"][0]["seconds"] < row["loaded"]
            call("runtime.monitor")
            sleep(.3)
            row["ready"] = call("runtime.monitor")
            print(model,"ready",row["ready"],flush=True)
            assert row["ready"]["session"]["model"] == model
            item, = call("import.add", paths=[str(sample(home))])["entries"]
            start = monotonic()
            preview = call("preview.request", entry_id=item["entry_id"], source_version=item["source_version"],
                           feature_id="transparent_image", schema_version=1, revision=1, purpose="draft",
                           viewport={"max_size":900}, options={
                               "enable_matting":True,"enable_layout":False,"enable_trim":False,"matting_model":model})
            row["preview"] = round(monotonic()-start,3)
            assert preview["details"]["matting_device"] == row["device"], preview
            call("import.clear")
            start = monotonic()
            if model == "ben3":
                reply = call("runtime.matting", action="release", model=model)
                assert not reply["error"] and not reply["session"], reply
            else:
                call("runtime.update", patch={"mattingIdle":"hidden"})
                call("runtime.visibility", hidden=True)
                sleep(3)
                reply = call("runtime.visibility", hidden=False)
                assert not reply["session"], reply
            row["release_checked"] = round(monotonic()-start,3)
            call("runtime.monitor")
            sleep(.5)
            row["released"] = call("runtime.monitor")
            assert not row["released"]["session"]
            print(model,"preview",row["preview"],"release check",row["release_checked"],row["released"],flush=True)
        (home/"result.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf8")
    finally:
        client.close()


if __name__=="__main__":
    main()
