"""对同一遮罩生成白底和深底成片，以实际最终 PNG 的 Alpha 合成为参照。"""
import argparse
import json
from pathlib import Path
from io import BytesIO
import sys
import time
import tempfile
import zipfile

from PIL import Image,ImageDraw,ImageFilter,ImageCms,JpegImagePlugin
import numpy as np

from ben2 import prepare, ROOT
from frozen import Client


def wait_check(client):
    client.call("runtime.start",action="check_env",model="ben2")
    for _ in range(600):
        env = client.call("runtime.get")
        if env["job"]["status"] != "running":
            assert env["job"]["status"]=="completed",env["job"]
            assert env["models"]["ben2"]["cuda"]
            return
        time.sleep(.25)
    raise TimeoutError("环境校验超时")


def detail_sample(dest):
    image = Image.new("RGBA",(813,688),(255,30,90,0))
    shadow = Image.new("RGBA",image.size)
    ImageDraw.Draw(shadow).ellipse((52,260,758,610),fill=(3,4,32,125))
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12)))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((81,85,672,536),radius=40,fill=(240,239,232,255))
    d.text((105,115),"PixelFlow 012345 6pt",font_size=12,fill=(7,21,201))
    for x in range(116,660,4):
        d.line((x,185,x,315),fill=(255,0,0,255),width=2)
        d.line((x+2,185,x+2,315),fill=(0,0,255,255),width=2)
    for y in range(365,510):
        d.line((120,y,658,y),fill=(252,96,8,round((y-365)*255/145)))
    profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    image.save(dest,icc_profile=profile.tobytes())


def measure(reference, decoded):
    diff = np.abs(np.asarray(reference,dtype=np.int16)-np.asarray(decoded,dtype=np.int16))
    return {"mae":round(float(diff.mean()),4),"p95":int(np.percentile(diff,95)),
            "p99":int(np.percentile(diff,99)),"max":int(diff.max())}


def run(exe, photo, home):
    prepare(home/"workspace",sys.executable,ROOT/"runtime/envs/ben2/.venv/Lib/site-packages",ROOT/"models/matting/ben2")
    if not photo:
        # 仅使用已有离线测试包中的照片，不将照片或模型写入发行包。
        with zipfile.ZipFile(ROOT/"dist/dlss5_bundle/source.zip") as z:
            key, = [k for k in z.namelist() if k.endswith("/gradio/test_data/cheetah2.jpg")]
            photo = home/"fur.jpg"
            photo.write_bytes(z.read(key))
    client = Client(exe,home)
    base = dict(feature_id="transparent_image",schema_version=1)
    def output(entry,name,**opts):
        target=home/name
        plan=client.call("output.plan",**base,entry_ids=[entry["entry_id"]],options=opts,
                         policy={"mode":"custom","root_dir":str(target)})
        job=client.job("batch.start","transparent_image",plan_id=plan["plan_id"])[0]
        view=client.call("result.open",**job)
        row, = [r for r in client.call("job.replay",job_id=job["job_id"])["events"] if r["type"]=="succeeded"]
        data=row["payload"]
        assert view["width"]==data["width"] and view["height"]==data["height"]
        return data

    stats={}
    try:
        client.call("runtime.update",patch={"device":"cuda","ben2":str(ROOT/"models/matting/ben2")})
        wait_check(client)
        print("已复检隔离环境",flush=True)
        image,=client.call("import.add",paths=[str(photo)])["entries"]
        mask=output(image,"BEN2",enable_layout=False,enable_trim=True,enable_matting=True,
                    matting_model="ben2",matting_refine=True,keep_matting=True,output_format="png")
        with Image.open(mask["path"]) as raw,Image.open(mask["matting_path"]) as kept:
            assert raw.size==kept.size and raw.tobytes()==kept.tobytes()
            edges=sum(kept.getchannel("A").histogram()[1:255])
            assert edges>0
            stats["alpha"]={"size":list(raw.size),"intermediate_pixels":edges}
        test=home/"details.png"
        detail_sample(test)
        rows=client.call("import.add",paths=[mask["matting_path"],str(test)])["entries"]
        assert len(rows)==2
        for name,entry in zip(("fur","details"),rows):
            for layout in (False,True):
                label=name+("-layout" if layout else "-direct")
                opts=dict(enable_layout=layout,enable_trim=False,canvas_color="#00000000",
                          canvas_w=800,canvas_h=780,subject_percent=94)
                png=output(entry,label+"-png",**opts,output_format="png")
                with Image.open(png["path"]) as file:
                    rgba=file.convert("RGBA")
                for bg in ("#FFFFFF","#151515"):
                    jpg_opts={**opts,"output_format":"jpg","jpg_background":bg}
                    key=label+"-"+bg[1:]
                    job=output(entry,key,**jpg_opts)
                    image=Image.new("RGBA",rgba.size,bg)
                    image.alpha_composite(rgba)
                    reference=image.convert("RGB")
                    info=job["details"]
                    assert info["jpg_background"]==bg and info["quality"]==95 and info["subsampling"]==0
                    assert info["color_conversion"]=="ICC → sRGB"
                    view=client.call("preview.request",**base,entry_id=entry["entry_id"],
                        source_version=entry["source_version"],revision=1,purpose="draft",
                        options=jpg_opts,viewport={"max_size":4096})
                    with Image.open(home/"workspace/cache/previews"/(view["resource_id"]+".png")) as preview:
                        assert preview.size==reference.size and preview.convert("RGB").tobytes()==reference.tobytes()
                    with Image.open(job["path"]) as actual:
                        assert actual.size==rgba.size and JpegImagePlugin.get_sampling(actual)==0
                        assert "sRGB" in ImageCms.getProfileName(BytesIO(actual.info["icc_profile"]))
                        metrics=measure(reference,actual)
                        diff=np.abs(np.asarray(reference,dtype=np.int16)-np.asarray(actual,dtype=np.int16))
                        a=np.asarray(rgba.getchannel("A"))
                        metrics["edge_mae"]=round(float(diff[(a>0)&(a<255)].mean()),4)
                        assert metrics["mae"]<6 and metrics["edge_mae"]<6
                        stats[key]=metrics
                        print(key,metrics,flush=True)
        (home/"result.json").write_text(json.dumps(stats,indent=2),encoding="utf-8")
    finally:
        client.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("engine",type=Path)
    parser.add_argument("--photo",type=Path,help="用于复测的本机照片")
    args=parser.parse_args()
    parent=ROOT/"build/acceptance"
    parent.mkdir(parents=True,exist_ok=True)
    home=Path(tempfile.mkdtemp(prefix="color-",dir=parent))
    print(home,flush=True)
    run(args.engine.resolve(),args.photo.resolve() if args.photo else None,home)
