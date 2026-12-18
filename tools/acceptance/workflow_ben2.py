"""本机真实 BEN2 验收。两份仓库示例只重映射目录，使用独立工作区和离线模型。"""
import argparse
import hashlib
import json
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path
from threading import Timer

from PIL import Image,ImageDraw
from pypdf import PdfReader

from ben2 import ROOT,prepare,sample
from color import wait_check
from frozen import Client


def pixels(path):
    with Image.open(path) as im:
        return hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest()


def inputs(root):
    dest = root/"素材"
    dest.mkdir()
    base = sample(root)
    for i in range(8):
        with Image.open(base) as im:
            draw = ImageDraw.Draw(im)
            draw.rounded_rectangle((182,218,313,276),radius=13,fill=(15,70+i*20,170-i*12))
            draw.text((232,225),str(i+1),fill="white",font_size=36)
            im.save(dest/f"产品_{i+1:02}.png")
    return dest


def main(exe):
    qa = ROOT/"build/acceptance"
    qa.mkdir(parents=True,exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="workflow-ben2-",dir=qa)).resolve()
    print(home,flush=True)
    weights = ROOT/"models/matting/ben2"
    prepare(home/"workspace",sys.executable,ROOT/"runtime/envs/ben2/.venv/Lib/site-packages",weights)
    from engine.adapters.documents import pdf_pictures
    client = Client(exe,home)
    call = client.call
    results = {}
    started = time.monotonic()

    def execute(method, plan):
        timeout = Timer(480,client.child.kill)
        timeout.start()
        try:
            job = call(method,plan_id=plan["plan_id"])
            while True:
                event = client.read()["params"]
                assert all(event.get(k)==v for k,v in job.items()),event
                kind = event["type"]
                if kind in ("finished","failed","blocked","succeeded"):
                    print(kind,event.get("node_id",""),str(event["payload"])[:260],flush=True)
                if kind=="finished":
                    assert event["payload"]["status"]=="completed",event
                    return {**job,**event["payload"]}
        finally:
            timeout.cancel()

    try:
        call("runtime.update",patch={"ben2":str(weights),"device":"cuda"})
        wait_check(client)
        status = call("runtime.get")["models"]["ben2"]
        print(status["detail"],flush=True)
        assert status["ready"] and status["cuda"],status
        src=inputs(home)
        ids = [x["entry_id"] for x in call("import.add",paths=[str(src)])["entries"]]
        assert len(ids)==8
        examples={}
        for parallel,name in enumerate(("抠图与排版","抠图留档与并行压缩")):
            flow = json.loads((ROOT/"docs/examples"/(name+".pixelflow.json")).read_text(encoding="utf-8-sig"))
            for node in flow["nodes"]:
                if node["kind"]=="path":
                    node["params"]["path"]=str(src if parallel else home/"串联")
            plan = call("workflow.plan",flow=flow,desktop=str(home/"桌面"),concurrency=3,entry_ids=ids)
            assert not plan["overwrites"]
            files = [Path(f) for f in plan["outputs"]]
            assert all(f.resolve().is_relative_to(home) for f in files)
            finished = execute("workflow.start",plan)
            assert all(f.is_file() for f in files)
            assert len(files)==(17 if parallel else 1)
            pdf, = [f for f in files if f.suffix==".pdf"]
            assert len(PdfReader(pdf).pages)==2
            pages = [list(pdf_pictures(str(pdf),i,(2100,2970))) for i in range(2)]
            assert list(map(len,pages))==[4,4]
            examples[name]=[pixels(BytesIO(pic.data)) for page in pages for pic in page]
            results[name]={**finished,"pdf":str(pdf),"pages":[4,4]}
            if parallel:
                pngs=sorted(f for f in files if f.suffix==".png")
                jpgs=sorted(f for f in files if f.suffix==".jpg")
                assert len(pngs)==len(jpgs)==8
                for path in pngs:
                    with Image.open(path) as im:
                        a=im.getchannel("A")
                        assert a.getextrema()[0]<32 and a.getextrema()[1]>180 and sum(a.histogram()[1:255])>0
                for path in jpgs:
                    with Image.open(path) as im:
                        assert im.size==(500,400) and im.mode=="RGB"
                assert examples[name]==list(map(pixels,pngs)), "PDF 图像与 PNG 像素不一致"
                assert len(set(examples[name]))==8
                for kind,outputs in (("transparent_image",pngs),("basic_process",jpgs)):
                    options = next(n["params"] for n in flow["nodes"] if n["kind"]==kind)
                    batch = call("output.plan",feature_id=kind,schema_version=1,entry_ids=ids,
                                 options=options,policy={"mode":"custom","root_dir":str(home/"单功能"/kind)})
                    assert all(Path(t["path"]).resolve().is_relative_to(home) for t in batch["targets"])
                    execute("batch.start",batch)
                    assert [pixels(t["path"]) for t in batch["targets"]]==list(map(pixels,outputs)),kind
        assert examples["抠图与排版"]==examples["抠图留档与并行压缩"]
        results.update(seconds=round(time.monotonic()-started,3),device="cuda",torch=status["torch"],
                       engine=str(exe or "source"),
                       pixel_comparisons={"pdf_pages":4,"png":8,"jpg":8,"matching":True})
        (home/"result.json").write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding="utf-8")
        print(results,flush=True)
    finally:
        client.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("exe",type=Path,nargs="?")
    args = parser.parse_args()
    main(args.exe.resolve() if args.exe else None)
