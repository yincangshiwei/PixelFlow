"""复用项目的已验证资源，批处理记录、输入、成片和缓存留在独立目录。"""
import argparse
import time
from pathlib import Path
from PIL import Image, ImageChops
from frozen import Client
from dlss import runtime_folder


def check_device(details, expect):
    assert details["backend"] == "Kandinsky ImageSR 2.0 W4A8", details
    cpu = details["device"] == "CPU"
    assert (details["peak_vram_mib"] == 0) == cpu, details
    if expect:
        assert cpu == (expect == "cpu"), details
    if expect == "offload":
        assert details.get("offload") and "系统内存" in details["warning"], details


def run(exe, root, sample, home, device="auto", factors=(4,2), expect=None, preview=False,
        size=(256,192)):
    source = home/"验证.png"
    with Image.open(sample) as raw:
        image = raw.convert("RGBA").resize(size)
    image.putalpha(Image.linear_gradient("L").resize(image.size))
    image.save(source)
    client = Client(exe, home, root)
    call = client.call
    try:
        call("hello")
        state = call("runtime.update", patch={"device": device})["imagesr"]
        assert Path(state["env_dir"]) == root/"runtime/envs/imagesr", state
        assert Path(state["default_dir"]) == root/"models/upscale/imagesr", state
        assert state["ready"] and state["weights"], state
        imported = call("import.add", paths=[str(source)])
        row, = imported["entries"]
        print("ImageSR", device, state["detail"], state["torch"], flush=True)
        for factor in factors:
            start = time.monotonic()
            params = {"factor":str(factor), "creativity":2}
            options = {"engine":"imagesr","engines":{"imagesr":params}}
            target = tuple(n*factor for n in size)
            print("ImageSR", size, params, "→", target, flush=True)
            if preview:
                view = call("preview.request", feature_id="upscale", schema_version=1, slot="imagesr",
                            entry_id=row["entry_id"], source_version=row["source_version"], purpose="draft",
                            revision=1, viewport={"max_size":256}, options=options)
                assert (view["width"], view["height"]) == target
                check_device(view["details"], expect)
                print("ImageSR 预览通过", view["details"], flush=True)
            plan = call("output.plan",feature_id="upscale",schema_version=1,
                        all_entries=imported["collection"]["id"],policy={"mode":"copy"},
                        options=options)
            job = call("batch.start",plan_id=plan["plan_id"])
            saved = None
            while True:
                event = client.read()["params"]
                assert event["job_id"] == job["job_id"]
                if event["type"]=="failed":
                    raise RuntimeError(event["payload"])
                if event["type"]=="succeeded":
                    saved = event["payload"]
                if event["type"]=="finished":
                    assert event["payload"]["status"]=="completed",event
                    break
            assert saved
            details = saved["details"]
            check_device(details, expect)
            assert details["original_size"] == list(size)
            assert details["output_size"] == list(target)
            with Image.open(saved["path"]) as output:
                assert output.size == target
                alpha = image.getchannel("A").resize(output.size,Image.Resampling.LANCZOS)
                assert not ImageChops.difference(alpha,output.getchannel("A")).getbbox()
            record = call("result.open",**job,feature_id="upscale",entry_id=row["entry_id"],artifact="main",
                          output_version=saved["output_version"],viewport={"max_size":256})
            assert (record["width"],record["height"]) == output.size
            print("ImageSR 批处理和回读通过", details, round(time.monotonic()-start, 2), "s", flush=True)
    finally:
        client.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample",type=Path)
    parser.add_argument("--engine",type=Path)
    parser.add_argument("--device", choices=("auto","cpu","cuda"), default="auto")
    parser.add_argument("--expect", choices=("cpu","cuda","offload"))
    parser.add_argument("--factor", type=int, choices=(1,2,4))
    parser.add_argument("--size", type=int, nargs=2, metavar=("WIDTH","HEIGHT"), default=(256,192))
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    if min(args.size) < 1 or args.size[0]*args.size[1] > (Image.MAX_IMAGE_PIXELS or 89478485):
        parser.error("请输入安全范围内的正整数尺寸")
    with runtime_folder(prefix="pf-sr-") as tmp:
        run(args.engine.resolve() if args.engine else None,args.root.resolve(),args.sample,Path(tmp).resolve(),
            args.device, (args.factor,) if args.factor else (4,2), args.expect, args.preview,
            tuple(args.size))
