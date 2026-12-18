"""核对相机 RAW 的实际像素、原片保护和重开回读。仅处理复制到临时目录的样本。

样本来源 https://github.com/letmaik/rawpy/tree/main/test ，不随软件分发。
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from time import perf_counter

import rawpy
from PIL import Image

from frozen import Client

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = {
    "iss030e122639.NEF":"5922721d13f11795557d97fdeb0a60b900086c402bc82a848ff280d15b99ffd4",
    "iss042e297200.NEF":"b21e9752aaf8e678fe4d8138986bc9819aa89b7b969a28d43c619af3bd6d58c1",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def run(exe,base):
    folder = ROOT/"build/acceptance"
    folder.mkdir(parents=True,exist_ok=True)
    report = []
    with tempfile.TemporaryDirectory(prefix="camera-",dir=folder) as tmp:
        home = Path(tmp).resolve()
        inputs = {}
        for name,expected in SAMPLES.items():
            path = home/name
            shutil.copyfile(base/name,path)
            assert digest(path)==expected,f"验收样本不匹配 {name}"
            inputs[name] = path
        client = Client(exe,home)
        call = client.call
        jobs = []
        try:
            params = dict(feature_id="transparent_image",schema_version=1)
            options = dict(enable_layout=False,enable_trim=False,output_format="png")
            entries = call("import.add",paths=[str(p) for p in inputs.values()])["entries"]
            assert len(entries)==len(inputs)
            for entry in entries:
                path = Path(entry["path"])
                with rawpy.imread(str(path)) as raw:
                    pixels = raw.postprocess(use_camera_wb=True,no_auto_bright=False,output_bps=8)
                expected_rgb = hashlib.sha256(pixels.tobytes()).hexdigest()
                h,w,_ = pixels.shape
                del pixels
                timings = []
                for revision in (1,2):
                    start = perf_counter()
                    preview = call("preview.request",**params,entry_id=entry["entry_id"],
                                    source_version=entry["source_version"],options=options,revision=revision,
                                    viewport={"max_size":512},purpose="draft")
                    timings.append(round(1000*(perf_counter()-start),1))
                    assert (preview["width"],preview["height"])==(w,h)
                    if revision==1:
                        resource_id = preview["resource_id"]
                    else:
                        assert resource_id==preview["resource_id"]
                plan = call("output.plan",**params,entry_ids=[entry["entry_id"]],options=options,
                            policy={"mode":"overwrite"})
                target, = plan["targets"]
                assert "RAW" in str(target["warnings"])
                png = Path(target["path"])
                assert png==path.with_suffix(".png"),png
                start = perf_counter()
                record, = client.job("batch.start","transparent_image",plan_id=plan["plan_id"],confirm_overwrite=True)
                elapsed = round(1000*(perf_counter()-start),1)
                with Image.open(png) as image:
                    assert image.format=="PNG" and image.size==(w,h)
                    assert image.convert("RGBA").getchannel("A").getextrema()==(255,255)
                    assert hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()==expected_rgb
                assert digest(path)==SAMPLES[path.name]
                view = call("result.open",**record)
                assert view["format"]=="png" and [view["width"],view["height"]]==[w,h]
                jobs.append(record)
                report.append(dict(name=path.name,width=w,height=h,source_sha256=digest(path),
                                   rgb_sha256=expected_rgb,preview_ms=timings,output_ms=elapsed))
                print(path.name,w,h,"预览",timings,"写出",elapsed,"ms",flush=True)
        finally:
            client.close()
        client = Client(exe,home)
        try:
            for record,sample in zip(jobs,report):
                view = client.call("result.open",**record)
                assert (view["width"],view["height"])==(sample["width"],sample["height"])
                assert digest(inputs[sample["name"]])==sample["source_sha256"]
        finally:
            client.close()
    suffix = "frozen" if exe else "source"
    (folder/("camera-raw-"+suffix+".json")).write_text(json.dumps(report,indent=2),encoding="utf8")
    print("原片摘要一致，PNG 像素与独立解码一致，重开回读通过")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engine",type=Path,nargs="?")
    parser.add_argument("--samples",type=Path,default=ROOT/"build/acceptance/camera-raw")
    args = parser.parse_args()
    run(args.engine.resolve() if args.engine else None,args.samples.resolve())
