"""黑盒验收发行包中的独立引擎。只使用临时目录，不继承源代码的工作目录。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from PIL import Image
from dng_fixture import make_dng


class Client:
    def __init__(self,exe,home,resource_root=None):
        env = {k:v for k,v in os.environ.items() if k.upper() not in ("PYTHONPATH","PYTHONHOME","VIRTUAL_ENV")}
        # 源码和冻结版跑同一套协议用例。仅源码入口需要在仓库根目录找 engine 模块。
        cmd = [str(exe)] if exe else [sys.executable,"-B","-X","utf8","-m","engine"]
        cwd = home if exe else Path(__file__).resolve().parents[2]
        if resource_root:
            cmd += ["--resource-root",str(resource_root)]
        self.child = subprocess.Popen([*cmd,"--data-dir",str(home/"workspace")],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env,cwd=cwd,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))

    def read(self):
        row = self.child.stdout.readline()
        if not row:
            raise OSError(f"独立引擎提前退出 {self.child.poll()}")
        return json.loads(row)

    def call(self, method, *, expect_error=False, **params):
        key = uuid4().hex
        packet = {"request_id":key,"protocol_version":1,"method":method,"params":params}
        self.child.stdin.write((json.dumps(packet,ensure_ascii=False)+"\n").encode("utf-8"))
        self.child.stdin.flush()
        result = self.read()
        field = "error" if expect_error else "result"
        assert result["request_id"]==key and field in result,result
        return result[field]

    def job(self,method,feature=None,**params):
        job = self.call(method,**params)
        records=[]
        while True:
            event = self.read()["params"]
            assert all(event[k]==v for k,v in job.items())
            if event["type"]=="failed":
                raise RuntimeError(str(event))
            if event["type"]=="finished":
                assert event["payload"]["status"]=="completed",event
                return records
            if event["type"]=="succeeded" and feature:
                info = event["payload"]
                records.append({"session_id":event["session_id"],"job_id":event["job_id"],
                                "entry_id":event["entry_id"],"feature_id":feature,"artifact":"main",
                                "output_version":info["output_version"],"viewport":{"max_size":160}})
            if event["type"]=="committed" and feature is None:
                records.append(event["payload"])

    def close(self):
        self.child.stdin.close()
        try:
            assert self.child.wait(30)==0
        finally:
            if self.child.poll() is None:
                self.child.kill()


def smoke(exe,home):
    src = home/"主题 图片"
    src.mkdir()
    photo=src/"素材.png"
    with Image.new("RGBA",(246,142),(120,53,180,180)) as image:
        image.save(photo)
    raw = make_dng(home/"输入.dng")
    raw_bytes = raw.read_bytes()
    start=time.monotonic()
    client = Client(exe,home)
    call = client.call
    records = []
    try:
        call("hello")
        print("握手",round(time.monotonic()-start,3),"s",flush=True)
        assert len(call("feature.list")["features"])==6
        assert call("font.list")["families"]
        call("runtime.update",patch={"placeholder":True})
        raw_id,img_id = [e["entry_id"] for e in call("import.add",paths=[str(raw),str(photo)])["entries"]]
        batches = [
            ("transparent_image",{"enable_layout":False},raw_id),
            ("basic_process",{"enable_format":True,"output_format":"webp"},img_id),
            ("metadata_edit",{"fields":{"title":{"enabled":True,"value":"成片"}}},img_id),
            ("image_overlay",{"elements":[{"type":"text","content":"PixelFlow","size":18}]},img_id),
            ("upscale",{},img_id),
            *[("img2doc",{"format":kind},img_id) for kind in ("PDF","DOCX","PPTX")],
        ]
        for i,(feature,options,entry) in enumerate(batches):
            config = {"mode":"overwrite"} if not i else {"mode":"custom","root_dir":str(home/"输出"/str(i))}
            plan = call("output.plan",feature_id=feature,schema_version=1,entry_ids=[entry],options=options,policy=config)
            results = client.job("batch.start",feature,plan_id=plan["plan_id"],confirm_overwrite=not i)
            assert len(results)==1
            view = call("result.open",**results[0])
            if not i:
                assert view["format"]=="png" and view["width"]==192 and raw.read_bytes()==raw_bytes
            if i==4:
                assert (view["width"],view["height"])==(492,284)
            records.extend(results)
            print("已回读",feature,view["format"],view["width"],view["height"],flush=True)
        flow = json.loads((Path(__file__).resolve().parents[2]/"docs/examples/抠图留档与并行压缩.pixelflow.json").read_text(encoding="utf-8-sig"))
        flow["nodes"][0]["params"]["path"]=str(src)
        flow["nodes"][1]["params"]["enable_matting"]=False
        plan=call("workflow.plan",flow=flow,desktop=str(home/"桌面"),concurrency=3)
        assert len(client.job("workflow.start",plan_id=plan["plan_id"]))==3
        call("runtime.start",action="detect")
        while True:
            runtime=call("runtime.get")
            if runtime["job"]["status"]!="running":
                assert runtime["job"]["status"]=="completed",runtime["job"]
                print("本机检测",runtime["report"]["gpu"],flush=True)
                break
            if time.monotonic()-start>150:
                raise TimeoutError("环境检测超时")
            time.sleep(.15)
    finally:
        client.close()
    again = Client(exe,home)
    try:
        assert len(again.call("session.list")["sessions"])==6
        for record in records:
            again.call("result.open",**record)
        assert again.call("workflow.list")["runs"][0]["status"]=="completed"
        print("已验证独立服务重启、六项功能、8 次回读、原件保护和并行工作流。",flush=True)
    finally:
        again.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("executable",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="PixelFlow smoke ") as temp:
        smoke(args.executable.resolve(),Path(temp).resolve())
