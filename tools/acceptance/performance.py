"""冻结引擎端到端压力测量，样本和工作区独立，每批逐项核对日志与实际成片。"""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import tempfile
from time import perf_counter
from uuid import uuid4

from PIL import Image,ImageDraw
from dng_fixture import make_dng
from frozen import Client
from kernels import case,ROOT
from memory_usage import peak_mib

FEATURE = dict(feature_id="transparent_image",schema_version=1)


def ms(then):
    return round((perf_counter()-then)*1000,1)


def stats(values):
    values = sorted(values)
    return {"n":len(values),"median_ms":round(statistics.median(values),1),
            "p95_ms":values[math.ceil(.95*len(values))-1],"worst_ms":values[-1]}


def generate(folder):
    folder.mkdir()
    paths=[]
    labels=[]
    for i in range(12):
        label = ["opaque","hair","edge","multi"][i%4]
        size=(3840,2160) if i<8 else (2048,1440)
        img=case(label,size)
        ImageDraw.Draw(img).text((size[0]//3,size[1]//2),"PixelFlow "+str(i),fill=(143,56,117),font_size=48)
        name=folder/(str(i)+"-"+label+".png")
        img.save(name)
        paths.append(str(name))
        labels.append(label+("-4K" if i<8 else "-2K"))
    paths.append(str(make_dng(folder/"fixture.dng",1920,1280)))
    labels.append("dng-synthetic")
    return paths,labels


def check_outputs(maps,expected,files):
    assert len(files)==len(expected)==len(maps)
    assert {str(p) for p in files}=={r["path"] for r in expected}=={m["path"] for m in maps}
    hashes=[]
    for path in sorted(files):
        with Image.open(path) as im:
            assert im.size==(1500,1500) and im.format=="PNG"
            hashes.append(hashlib.sha256(im.tobytes()).hexdigest())
    return hashes


def batch(c,rows,dest,cancel=False):
    options={"enable_trim":True,"enable_layout":True,"canvas_w":1500,"canvas_h":1500,"output_format":"png"}
    start=perf_counter()
    plan=c.call("output.plan",**FEATURE,entry_ids=[r["entry_id"] for r in rows],
                options=options,policy={"mode":"custom","root_dir":str(dest)})
    planning=ms(start)
    start=perf_counter()
    job=c.call("batch.start",plan_id=plan["plan_id"])
    events=[]
    pairs=[]
    first=None
    cancelling=None
    acknowledged=False
    while True:
        packet=c.read()
        if "request_id" in packet:
            assert packet["request_id"]==request and packet["result"]["cancelling"]
            acknowledged=True
            continue
        event=packet["params"]
        assert event["job_id"]==job["job_id"]
        events.append(event)
        if event["type"]=="failed":
            raise AssertionError(event)
        if event["type"]=="succeeded":
            pairs.append(event["payload"])
            if cancel and first is None:
                first=Path(pairs[0]["path"])
                stamp=first.stat().st_mtime_ns
        if cancel and first and cancelling is None and event["type"]=="processing":
            cancelling=perf_counter()
            request=uuid4().hex
            frame={"protocol_version":1,"method":"batch.cancel","request_id":request,"params":job}
            c.child.stdin.write((json.dumps(frame)+"\n").encode())
            c.child.stdin.flush()
        if event["type"]=="finished":
            break
    elapsed=ms(start)
    info={"plan_ms":planning,"run_ms":elapsed,"succeeded":len(pairs)}
    if cancel:
        assert acknowledged and event["payload"]["status"]=="cancelled"
        info["cancel_ms"]=ms(cancelling)
        assert 0<len(pairs)<len(rows)
    else:
        assert event["payload"]["status"]=="completed"
        info["images_per_second"]=round(len(rows)*1000/elapsed,3)
    saved=c.call("job.replay",job_id=job["job_id"])
    assert not saved["more"] and saved["events"]==events
    if cancel:
        finish=c.job("batch.resume","transparent_image",**job,mode="resume")
        assert len(pairs)+len(finish)==len(rows)
        assert first.stat().st_mtime_ns==stamp
        more=c.call("job.replay",job_id=finish[-1]["job_id"])
        pairs.extend(r["payload"] for r in more["events"] if r["type"]=="succeeded")
    files=[p for p in dest.rglob("*") if p.is_file()]
    hashes=check_outputs(pairs,plan["targets"],files)
    info["peak_mib"]=peak_mib(c.child.pid)
    return info,hashes


def stress(exe,home):
    inputs,labels=generate(home/"inputs")
    first=perf_counter()
    client=Client(exe,home)
    report={"system":platform.system(),"arch":platform.machine(),"input_count":len(inputs)}
    try:
        client.call("hello")
        report["process_handshake_ms"]=ms(first)
        t=perf_counter()
        rows=client.call("import.add",paths=inputs)["entries"]
        assert [r["path"] for r in rows]==inputs
        report["import_ms"]=ms(t)
        values=defaultdict(list)
        resources={}
        cold, warm = [], []
        for i in range(1+len(rows)*3):
            row=rows[i%len(rows)]
            label=labels[i%len(rows)]
            t=perf_counter()
            view=client.call("preview.request",**FEATURE,entry_id=row["entry_id"],
                   source_version=row["source_version"],purpose="draft",revision=i,
                   options={"canvas_w":1500,"canvas_h":1500},viewport={"max_size":420})
            latency=ms(t)
            assert view["pixel_width"]==420 and view["revision"]==i
            assert (home/"workspace/cache/previews"/(view["resource_id"]+".png")).is_file()
            entry=row["entry_id"]
            if entry in resources:
                assert resources[entry]==view["resource_id"],f"{label} 未复用首次预览"
                warm.append(latency)
            else:
                resources[entry]=view["resource_id"]
                cold.append(latency)
            if not i:
                report["first_preview_ms"]=latency
                report["start_to_first_preview_ms"]=ms(first)
                print("startup",report,flush=True)
            else:
                values[label].append(latency)
        report["switch"]=stats([t for group in values.values() for t in group])
        report["first_per_input"]=stats(cold)
        report["repeat_per_input"]=stats(warm)
        report["by_sample"]={k:stats(v) for k,v in values.items()}
        report["peak_after_preview_mib"]=peak_mib(client.child.pid)
        print("switch",report["switch"],flush=True)
        print("首次",report["first_per_input"],"复用",report["repeat_per_input"],flush=True)
        baseline=None
        report["batches"]=[]
        for i in range(4):
            result,hashes=batch(client,rows,home/("batch"+str(i)),cancel=i==3)
            if baseline is None:
                baseline=hashes
            assert baseline==hashes
            report["batches"].append(result)
            print("batch",i,result,flush=True)
        report["matching_output_hashes"]=len(baseline)
        report["peak_engine_mib"]=peak_mib(client.child.pid)
    finally:
        client.close()
    later=perf_counter()
    again=Client(exe,home)
    try:
        again.call("hello")
        sessions=again.call("session.list")["sessions"]
        assert sessions[0]["counts"]["success"]==len(inputs)
        report["restart_restore_ms"]=ms(later)
    finally:
        again.close()
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("engine",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="PF measurement ") as folder:
        result=stress(args.engine.resolve(),Path(folder).resolve())
    directory=ROOT/"build/acceptance"
    directory.mkdir(parents=True,exist_ok=True)
    (directory/"performance.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print("restart",result["restart_restore_ms"],flush=True)
