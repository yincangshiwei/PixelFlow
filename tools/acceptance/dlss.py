"""只用仓库已有的离线测试包验证冻结服务的放大链路。不会下载或更改应用环境。"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageChops
from frozen import Client

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from core.upscale.bundle_installer import match_entries
from core.upscale.runtime_bundle import REQUIRED_FILES, KNOWN_SHA256

# 对应旧版离线样本校验记录。运行前先核对完整源包，再核对每个必要文件的字节。
SOURCE = "af4f84054920b2c7acb7f0d257e8360fc30ed2b213625c34c95f43e09e3e2bce"


@contextmanager
def runtime_folder(prefix):
    # 渲染已结束时，驱动的 nvngx_update.exe 仍可能持有 host 目录数十秒。
    # 只等待驱动自然释放本次的临时目录，超时或其他清理错误仍然失败。
    temporary = tempfile.TemporaryDirectory(prefix=prefix)
    try:
        yield temporary.name
    finally:
        deadline = time.monotonic() + 90
        delay = 0.1
        while True:
            try:
                temporary.cleanup()
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                    raise
                time.sleep(delay)
                delay = min(1.0, delay * 2)


def fixture(source, target):
    with source.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SOURCE:
            raise ValueError("离线测试包不匹配")
    with zipfile.ZipFile(source) as data:
        names = match_entries(data.namelist())
        for name, _, _ in REQUIRED_FILES:
            out = target / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with data.open(names[name]) as entry, out.open("xb") as f:
                shutil.copyfileobj(entry, f)
            with out.open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest().upper()
            if digest != KNOWN_SHA256[name]:
                raise ValueError("离线文件不匹配 " + name)


def sample(src):
    image = Image.new("RGBA", (640,480), (0,0,0,0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((28,28,598,438),radius=68,fill=(71,152,233,245))
    draw.ellipse((234,152,375,319),fill=(240,151,50,255))
    draw.text((80,300),"PixelFlow",fill="white",font_size=64)
    image.save(src)
    return image


def verify(call, runtime):
    call("runtime.update", patch={"enginePath":str(runtime)})
    call("runtime.start", action="verify")
    deadline = time.monotonic()+60
    while time.monotonic() < deadline:
        r = call("runtime.get")
        if r["job"]["status"] != "running":
            break
        time.sleep(.2)
    assert r["job"]["status"] == "completed",r["job"]
    b = r["report"]["dlss"]
    assert not r["settings"]["placeholder"] and not r["settings"]["skipGpu"]
    print("离线运行时验证",r["report"]["gpu"],b["ready"],b["reasons"],flush=True)
    assert b["verified"] and b["usable"] and b["ready"]
    assert len(b["files"])==5 and all(f["match"] is True for f in b["files"])


def smoke(exe, home, source):
    runtime = home / "sample"
    fixture(source, runtime)
    src = home / "输入.png"
    image = sample(src)
    client = Client(exe, home)
    call = client.call
    try:
        call("hello")
        verify(call, runtime)
        row, = call("import.add", paths=[str(src)])["entries"]
        plan = call("output.plan",feature_id="upscale",schema_version=1,entry_ids=[row["entry_id"]],
                    options={"output_format":"png"}, policy={"mode":"copy"})
        token = call("batch.start",plan_id=plan["plan_id"])
        while True:
            e = client.read()["params"]
            assert e["job_id"] == token["job_id"]
            if e["type"]=="failed":
                raise RuntimeError(e["payload"])
            if e["type"]=="succeeded":
                saved = e["payload"]
                details = saved["details"]
                print(json.dumps(details,ensure_ascii=False),flush=True)
                assert details["backend"]=="native(feature-18)" and details["feature_18_verified"]
                assert details["alpha_preserved"]
                with Image.open(saved["path"]) as out:
                    assert out.size == (1280,960)
                    alpha = image.getchannel("A").resize(out.size,Image.Resampling.LANCZOS)
                    assert ImageChops.difference(alpha,out.getchannel("A")).getbbox() is None
            if e["type"]=="finished":
                assert e["payload"]["status"]=="completed"
                break
        result = call("result.open",**token,feature_id="upscale", entry_id=row["entry_id"],
                      artifact="main",output_version=saved["output_version"],viewport={"max_size":256})
        assert (result["width"],result["height"]) == (1280,960)
    finally:
        client.close()


def desktop(exe, home, source):
    fixture(source, home/"sample")
    sample(home/"输入.png")
    result = subprocess.run(
        ["node", "test/packaged.cjs", exe, "standard", "--dlss"],
        cwd=ROOT/"desktop", timeout=360, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
        env={**os.environ,"PF_PYTHON":sys.executable,"PF_VERIFIED_DLSS_TEST_ROOT":str(home)},
    )
    print(result.stdout.decode("utf-8",errors="replace"),end="",flush=True)
    result.check_returncode()


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("exe",type=Path)
    parser.add_argument("--desktop",action="store_true",help="参数传入标准版 PixelFlow.exe，改为操作成包窗口")
    parser.add_argument("--source",type=Path,default=ROOT/"dist/dlss5_bundle/source.zip")
    args = parser.parse_args()
    with runtime_folder(prefix="PF-DLSS-") as directory:
        check = desktop if args.desktop else smoke
        check(args.exe.resolve(),Path(directory).resolve(),args.source.resolve())
