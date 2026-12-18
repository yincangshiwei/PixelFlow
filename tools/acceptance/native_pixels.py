"""对比同一冻结引擎在有无可选像素库时的预览和成片。仅使用临时数据和临时副本。"""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
from time import perf_counter

from PIL import Image

from frozen import Client
from kernels import case


def pixels(path):
    with Image.open(path) as im:
        assert im.size == (1250, 950)
        alpha = im.getchannel("A")
        assert alpha.getextrema() == (0,255)
        return sha256(im.convert("RGBA").tobytes()).hexdigest()


def outputs(exe, home, files, native):
    home.mkdir()
    client = Client(exe,home)
    try:
        entries = client.call("import.add",paths=files)["entries"]
        assert len(entries)==len(files)
        params = dict(feature_id="transparent_image",schema_version=1,options={
            "enable_layout":True,"enable_trim":True,"canvas_w":1250,"canvas_h":950,
            "canvas_color":"#00000000","output_format":"png"})
        hashes = []
        for i,entry in enumerate(entries):
            view = client.call("preview.request",entry_id=entry["entry_id"],revision=i+1,
                               source_version=entry["source_version"],purpose="draft",
                               viewport={"max_size":2048},**params)
            path = home/"workspace/cache/previews"/(view["resource_id"]+".png")
            hashes.append(pixels(path))
        plan = client.call("output.plan",entry_ids=[e["entry_id"] for e in entries],
                           policy=dict(mode="custom",root_dir=str(home/"成片")),**params)
        begin = perf_counter()
        written = client.job("batch.start",params["feature_id"],plan_id=plan["plan_id"])
        elapsed = perf_counter()-begin
        assert len(written)==len(entries)
        assert hashes==[pixels(target["path"]) for target in plan["targets"]]
        print("Rust" if native else "NumPy",len(entries),"张预览与成片一致，批处理",round(elapsed,3),"秒")
    finally:
        client.close()
    log = home/"workspace/logs/debug.log"
    trace = log.read_text(encoding="utf-8") if log.is_file() else ""
    assert ("透明缩放已启用 Rust" in trace) == native, trace[-600:]
    return hashes


def check(executable):
    original = executable.resolve(strict=True)
    dll = original.parent/"_internal/pixelflow_native/pixels.dll"
    assert dll.is_file(), "需要带有像素加速库的 Windows 测试包"
    with tempfile.TemporaryDirectory(prefix="PF 像素 ") as work:
        root = Path(work)
        src = []
        for label in ("hair","edge","subjects"):
            file = root/(label+".png")
            with case(label,(3840,2160)) as image:
                image.save(file)
            src.append(str(file))
        dest = root/"引擎副本"
        shutil.copytree(original.parent,dest,ignore=shutil.ignore_patterns("pixelflow_native"))
        assert not (dest/"_internal/pixelflow_native").exists()
        a = outputs(original,root/"加速",src,True)
        b = outputs(dest/original.name,root/"基准",src,False)
        assert a==b
        print("✓ 两条路径全部 RGBA 字节相同，已核对实际启用记录")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("engine",type=Path)
    check(parser.parse_args().engine)
