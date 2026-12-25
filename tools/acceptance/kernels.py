"""使用固定样本，在独立进程中核对 NumPy 和可选 Rust 内核的裁剪框及像素摘要。"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

from PIL import Image, ImageDraw
from memory_usage import peak_mib

ROOT = Path(__file__).resolve().parents[2]


def case(label, dims):
    if label=="camera":
        from camera_raw import SAMPLES, digest
        import rawpy
        photo = ROOT/"build/acceptance/camera-raw/iss030e122639.NEF"
        assert digest(photo)==SAMPLES[photo.name]
        with rawpy.imread(str(photo)) as raw:
            return Image.fromarray(raw.postprocess(use_camera_wb=True,no_auto_bright=False,output_bps=8))
    w,h = dims
    if label=="opaque":
        base = Image.new("RGB",dims,(68,45,193))
        drawer = ImageDraw.Draw(base)
        for i in range(0,w,48):
            drawer.line((i,0,i//2,h),fill="red",width=2)
        return base
    base = Image.new("RGBA",dims,(170,235,220,0))
    drawer = ImageDraw.Draw(base)
    if label in ("edge","dense"):
        drawer.rectangle((0,0,w-1,h-1),outline=(125,53,95,30),width=2 if label=="edge" else 32)
    drawer.ellipse((w//14,h//7,w//2,h-65),fill=(170,52,124,230))
    drawer.rounded_rectangle((w//2+65,62,w-50,h*4//5),radius=41,fill=(7,23,184,255))
    for i in range(10,160,2):
        drawer.line((w//3, h//2, w//2+i,37+i),width=1,fill=(250,i,245,i))
    if label=="hair":
        drawer.line((w//3,h//2,w//2,0),width=2,fill=(233,109,33,15))
    return base


def run(which,label,library=None):
    sys.path.insert(0,str(ROOT))
    from core import image_processor as mod, rust_pixels
    # 不受调用者 PF_DEV_PIXELS 开关影响，始终保留真正的无库对照。
    backend = rust_pixels.RustPixels(library) if which == "rust" else None
    rust_pixels.bundled_pixels = lambda: backend
    resize = mod._resize_rgba_premultiplied
    im = case(label,(3840,2160) if label!="dense" else (1024,768))
    times = {"trim":[],"resize":[]}
    for _ in range(5 if library else (3 if label!="dense" else 1)):
        t=time.perf_counter()
        cut,box = mod.trim_transparent(im)
        u=time.perf_counter()
        scaled = resize(cut,(1260,800),Image.Resampling.LANCZOS)
        v=time.perf_counter()
        times["trim"].append((u-t)*1e3)
        times["resize"].append((v-u)*1e3)
        signature = sha256(scaled.tobytes()).hexdigest()
        scaled.close()
        cut.close()
    return {**{k:round(statistics.median(v),2) for k,v in times.items()},"peak_mib":peak_mib(),
            "box":box,"sha256":signature}


def compare(library=None,camera=False):
    expected = json.loads((ROOT/"tests/fixtures/pixel_kernels.json").read_text(encoding="utf-8"))
    results = {}
    for label in ["opaque","subjects","hair","edge","dense"]+(["camera"] if camera else []):
        pair={}
        for which in ["desktop"]+(["rust"] if library else []):
            args = ["--rust",str(library.resolve())] if library else []
            data = subprocess.check_output([sys.executable,"-B",__file__,"--run",which,label,*args],cwd=ROOT)
            pair[which] = json.loads(data)
        for key in ("box","sha256"):
            assert all(entry[key]==expected[label][key] for entry in pair.values()),(label,key,pair)
        print(label,"裁剪框与像素一致",[(k,v["resize"],v["peak_mib"]) for k,v in pair.items()],flush=True)
        results[label]=pair
    directory = ROOT/"build/acceptance"
    directory.mkdir(parents=True,exist_ok=True)
    (directory/("kernels-rust.json" if library else "kernels.json")).write_text(json.dumps(results,indent=2),encoding="utf8")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",nargs=2,help=argparse.SUPPRESS)
    parser.add_argument("--rust",type=Path,help="本地编译的 rust_pixels 动态库，只用于性能对照")
    parser.add_argument("--camera",action="store_true",help="附加 camera_raw.py 校验的实拍 NEF")
    args = parser.parse_args()
    if args.run:
        print(json.dumps(run(*args.run,args.rust)))
    else:
        compare(args.rust,args.camera)
