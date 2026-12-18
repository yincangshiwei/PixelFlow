"""强制结束本脚本启动的引擎，在隔离目录核对原图覆盖、重启续跑和独立分支。"""
import argparse
import json
import tempfile
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

from frozen import Client


def recovery(executable,home):
    source = home/"照片"
    source.mkdir()
    sizes = [(460+i*10,300) for i in range(4)]
    files = []
    for i,size in enumerate(sizes):
        files.append(source/f"产品 {i}.png")
        with Image.new("RGBA",size,(35,90,140+i*20,255)) as image:
            image.save(files[-1])

    example = Path(__file__).resolve().parents[2]/"docs/examples/抠图留档与并行压缩.pixelflow.json"
    flow = json.loads(example.read_text(encoding="utf-8-sig"))
    folder,photo,document,_ = flow["nodes"]
    folder["params"]["path"] = str(source)
    photo["params"].update(enable_matting=False,enable_layout=True,canvas_w=1024,canvas_h=1024)
    photo["output"]["options"]["mode"] = "overwrite"
    document["output"]["options"]["routing"] = "local"

    first = Client(executable,home)
    with first.child:
        plan = first.call("workflow.plan",flow=flow,desktop=str(home/"桌面"),concurrency=1)
        outputs = [Path(name) for name in plan["outputs"]]
        if set(map(Path,plan["overwrites"]))!=set(files) or not all(p.resolve().is_relative_to(home) for p in outputs):
            raise ValueError("验收输出超出本次临时目录")
        job = first.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True)
        while True:
            event = first.read()["params"]
            if event["type"] in ("finished","failed"):
                raise RuntimeError(event)
            if event["type"]=="committed" and event["payload"]["path"]==str(files[0]):
                # 此时覆盖原件的提交已落盘，节点仍有后续条目。
                first.child.kill()
                first.child.wait(timeout=15)
                break
    assert first.child.returncode!=0
    written = files[0].stat()
    run = job["run_id"]
    stage = home/"workspace/workflows/runs"/run/"stage"
    assert (stage/"originals.json").is_file()
    assert len(list((stage/"originals").glob("*.png")))==len(files)

    second = Client(executable,home)
    try:
        state = second.call("workflow.snapshot",run_id=run)["state"]
        assert state["status"]=="interrupted",state
        resumed = second.job("workflow.retry",**job,execution_key=plan["execution_key"],confirm_overwrite=True)
        assert not any(row["path"]==str(files[0]) for row in resumed)
        final = second.call("workflow.snapshot",run_id=run)["state"]
        assert final["attempt"]==2 and final["status"]=="completed",final
        history = second.call("workflow.replay",run_id=run)
        assert not history["more"]
        events = history["events"]
        assert [e["seq"] for e in events]==list(range(1,len(events)+1))
        committed = [Path(e["payload"]["path"]) for e in events if e["type"]=="committed"]
        assert sorted(committed)==sorted(outputs) and len(committed)==9,committed
        assert not stage.exists()
    finally:
        second.close()

    after = files[0].stat()
    assert (after.st_ino,after.st_mtime_ns)==(written.st_ino,written.st_mtime_ns)
    for path in files:
        with Image.open(path) as im:
            assert im.size==(1024,1024)
    jpgs = sorted(p for p in outputs if p.suffix==".jpg")
    assert len(jpgs)==len(sizes)
    for path,size in zip(jpgs,sizes):
        with Image.open(path) as im:
            assert im.size==size,"压缩分支误用了覆盖后的原图"
    pdf, = [p for p in outputs if p.suffix==".pdf"]
    assert len(PdfReader(pdf).pages)==1
    print("首张覆盖后强制中断，重启第 2 轮完成。4 份原图快照、4 个覆盖目标、4 张原尺寸 JPG 和 1 页 PDF 对账通过，首张未重写，暂存目录已清理。")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("executable",nargs="?",type=Path,help="冻结引擎路径，省略时启动当前源码")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="PixelFlow workflow ") as temp:
        recovery(args.executable.resolve() if args.executable else None,Path(temp).resolve())
