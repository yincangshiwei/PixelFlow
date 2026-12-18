"""实际 BEN2 推理。测试重命名检查点、同名目录冲突和文件失效后的拦截。"""
import argparse
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile

from PIL import Image

from ben2 import ROOT, prepare, sample
from device import check_env
from frozen import Client


def check(exe, home):
    weights = ROOT / "models/matting/ben2"
    prepare(home / "workspace", sys.executable, ROOT / "runtime/envs/ben2/.venv/Lib/site-packages", weights)
    src = sample(home)
    custom = home / "自定义模型"
    custom.mkdir()
    renamed = custom / "选定的权重.safetensors"
    shutil.copyfile(weights / "model.safetensors", renamed)
    # 如果加载器忽略文件名、优先尝试所在目录的默认权重，本用例必须失败。
    (custom / "model.safetensors").write_bytes(b"invalid")
    client = Client(exe, home)
    call = client.call
    try:
        check_env(client, True)
        row, = call("import.add", paths=[str(src)])["entries"]
        params = dict(feature_id="transparent_image", schema_version=1, entry_ids=[row["entry_id"]],
                      options={"enable_matting":True, "enable_trim":False, "enable_layout":False,
                               "matting_model":"ben2", "output_format":"png"},
                      policy={"mode":"custom", "root_dir":str(home / "输出")})

        def process(path):
            state = call("runtime.update", patch={"ben2":str(path), "device":"cuda"})
            resolved = Path(state["models"]["ben2"]["weight"])
            assert resolved == (path / "model.safetensors" if path.is_dir() else path)
            plan = call("output.plan", **params)
            job, = client.job("batch.start", "transparent_image", plan_id=plan["plan_id"])
            events = call("job.replay", job_id=job["job_id"])["events"]
            entry, = [e["payload"] for e in events if e["type"] == "succeeded"]
            assert entry["details"]["matting_device"].startswith("cuda")
            with Image.open(entry["path"]) as image:
                assert image.size == (500, 400)
                lo, hi = image.getchannel("A").getextrema()
                assert lo < 32 and hi > 200
                result = hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()
            print(resolved.name, result, flush=True)
            return result

        reference = process(weights)
        assert process(renamed) == reference
        renamed.rename(custom / "已移动.safetensors")
        assert "权重" in call("output.plan", expect_error=True, **params)["message"]
        print("移动后阻止新任务，未切换到同目录的其他权重", flush=True)
        legacy = weights / "BEN2_Base.pth"
        if legacy.is_file():
            process(legacy)
    finally:
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engine", type=Path, nargs="?")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="PF-BEN2-") as temp:
        check(args.engine.resolve() if args.engine else None, Path(temp).resolve())
