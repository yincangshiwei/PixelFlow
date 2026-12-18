"""通过正式协议核对跨 revision 的预览复用。默认跑源码和本机 CPU 样本。

python tools/acceptance/preview_cache.py [引擎路径] --input-dir build/acceptance --cases jpg ben2 dlss
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter

from PIL import Image

import ben2
import dlss
from color import wait_check
from frozen import Client
from performance import ms

ROOT = ben2.ROOT


def source_jpg(home, folder):
    src = home / "输入.jpg"
    if folder:
        candidates = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg")]
        if not candidates:
            raise ValueError(f"目录中没有 JPG 照片 {folder}")
        shutil.copyfile(max(candidates, key=lambda p: (p.stat().st_size, p.name)), src)
    else:
        with Image.open(ben2.sample(home)) as image:
            image.save(src, quality=95)
    return src


def check_pixels(case, src, view, png):
    evidence = {}
    with Image.open(png) as image:
        assert image.size == (view["pixel_width"], view["pixel_height"]) and image.format == "PNG"
        if case == "jpg":
            assert view["format"] == "jpg" and image.mode == "RGB"
        elif case == "ben2":
            alpha = image.getchannel("A")
            evidence["intermediate_pixels"] = sum(alpha.histogram()[1:255])
            assert alpha.getextrema()[0] < alpha.getextrema()[1]
            assert evidence["intermediate_pixels"] > 0
            evidence["matting_device"] = view["details"]["matting_device"]
            assert evidence["matting_device"].startswith("cuda")
        else:
            details = view["details"]
            evidence["backend"] = details["backend"]
            if case == "dlss":
                assert details["backend"] == "native(feature-18)" and details["feature_18_verified"]
                assert details["alpha_preserved"]
            else:
                assert details["backend"] == "placeholder(LANCZOS)"
            with Image.open(src) as original:
                assert image.size == (2 * original.width, 2 * original.height)
                alpha = original.getchannel("A").resize(image.size, Image.Resampling.LANCZOS)
                assert alpha.tobytes() == image.getchannel("A").tobytes()
        image.load()
    return evidence


def measure(client, home, case, src, options):
    row, = client.call("import.add", paths=[str(src)])["entries"]
    params = dict(feature_id="upscale" if case in ("dlss", "placeholder") else "transparent_image",
                  schema_version=1, entry_id=row["entry_id"], source_version=row["source_version"],
                  options=options, purpose="draft", viewport={"max_size":4096}, slot="draft")
    timings = []
    for revision in (1, 2, 3):
        started = perf_counter()
        view = client.call("preview.request", revision=revision, **params)
        timings.append(ms(started))
        assert view["revision"] == revision and view["version"] == row["source_version"]
        png = home / "workspace/cache/previews" / (view["resource_id"] + ".png")
        signature = (view["resource_id"], png.stat().st_mtime_ns, hashlib.sha256(png.read_bytes()).hexdigest())
        if revision == 1:
            original = signature
            evidence = check_pixels(case, src, view, png)
        else:
            assert signature == original, f"{case} 在新 revision 下未复用同一份预览"
    return {"first_ms":timings[0], "repeat_ms":timings[1:], "resource_reused":True,
            "size":[view["pixel_width"], view["pixel_height"]], "png_sha256":original[2], **evidence}


def run(args, case, home):
    if case == "ben2":
        ben2.prepare(home/"workspace", sys.executable, args.libraries.resolve(), args.weights.resolve())
    if case == "dlss":
        dlss.fixture(args.source, home/"runtime")
    if case in ("jpg", "ben2"):
        src = source_jpg(home, args.input_dir)
        options = dict(enable_trim=False, enable_layout=False)
        if case == "jpg":
            options.update(output_format="jpg", jpg_background="#FFFFFF")
        else:
            options.update(enable_matting=True, matting_model="ben2", matting_refine=True)
    else:
        src = home/"输入.png"
        dlss.sample(src).close()
        options = {"output_format":"png"}

    client = Client(args.engine.resolve() if args.engine else None, home)
    try:
        client.call("hello")
        if case == "ben2":
            client.call("runtime.update", patch={"device":"cuda", "ben2":str(args.weights.resolve())})
            wait_check(client)
        elif case == "dlss":
            dlss.verify(client.call, home/"runtime")
        elif case == "placeholder":
            client.call("runtime.update", patch={"placeholder":True})
        return measure(client, home, case, src, options)
    finally:
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path, nargs="?", help="独立引擎，省略时启动当前源码")
    parser.add_argument("--cases", nargs="+", choices=("jpg","placeholder","ben2","dlss"), default=["jpg","placeholder"])
    parser.add_argument("--input-dir", type=Path, help="用目录中体积最大的 JPG 测试普通预览和 BEN2，默认生成样本")
    parser.add_argument("--libraries", type=Path, default=ROOT/"runtime/envs/ben2/.venv/Lib/site-packages")
    parser.add_argument("--weights", type=Path, default=ROOT/"models/matting/ben2")
    parser.add_argument("--source", type=Path, default=ROOT/"dist/dlss5_bundle/source.zip")
    args = parser.parse_args()
    reports = ROOT/"build/acceptance"
    reports.mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix="preview-cache-", dir=reports)) / "result.json"
    print(report, flush=True)
    results = {"engine":"frozen" if args.engine else "source"}
    with dlss.runtime_folder(prefix="PF-preview-") as folder:
        for case in dict.fromkeys(args.cases):
            home = Path(folder).resolve() / case
            home.mkdir()
            results[case] = run(args, case, home)
            print(case, results[case], flush=True)
            report.write_text(json.dumps(results, indent=2), encoding="utf-8")
