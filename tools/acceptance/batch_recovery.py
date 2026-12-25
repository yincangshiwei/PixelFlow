"""在独立目录强制结束本脚本启动的批处理，核对未完成项、冲突保护和重启回读。"""
import argparse
import tempfile
from pathlib import Path

from PIL import Image

from frozen import Client


def recovery(executable, home, level):
    src = home / "原图"
    src.mkdir()
    files = [src / f"素材 {i}.png" for i in range(4)]
    for i, path in enumerate(files):
        with Image.new("RGB", (600 + i * 10, 440), (120, 30 + i * 20, 55)) as image:
            image.save(path)
    original = [p.read_bytes() for p in files]
    feature = "transparent_image"
    first = Client(executable, home)
    with first.child:
        first.call("runtime.update", patch={"batchAcceleration": level})
        entries = first.call("import.add", paths=[str(p) for p in files])["entries"]
        ids = [entry["entry_id"] for entry in entries]
        plan = first.call("output.plan", feature_id=feature, schema_version=1, entry_ids=ids,
                          options={"canvas_w": 1728, "canvas_h": 1330, "enable_layout": True},
                          policy={"mode": "custom", "root_dir": str(home / "成片")})
        paths = [Path(t["path"]) for t in plan["targets"]]
        if len(paths) != 4 or not all(p.resolve().is_relative_to(home / "成片") for p in paths):
            raise ValueError("目标与本次验收目录不匹配")
        job = first.call("batch.start", plan_id=plan["plan_id"])
        started = set()
        committed = set()
        while True:
            event = first.read()["params"]
            if event["type"] in ("failed", "finished"):
                raise RuntimeError(event)
            if event["type"] == "processing":
                started.add(event["entry_id"])
            if event["type"] == "succeeded":
                committed.add(event["entry_id"])
            # 并行模式可能先派发后面的条目。等待首张提交且第二张在途，保证两组使用同一中断点。
            if ids[0] in committed and ids[1] in started:
                first.child.kill()
                first.child.wait(timeout=15)
                break
    assert first.child.returncode != 0 and paths[0].is_file() and not any(p.exists() for p in paths[1:])
    # 并行编码会在提交前写同目录暂存文件。强制终止绕过 finally，重启不能凭文件名前缀删除用户目录中的文件。
    staged = {path: path.read_bytes() for path in paths[0].parent.iterdir() if path not in paths}
    if level == "off":
        assert not staged, list(staged)
    else:
        assert len(staged) <= len(started) - 1, list(staged)
        assert all(path.match(".pixelflow-????????.png") for path in staged), list(staged)
        print("并行中断时已有的编码暂存文件", len(staged))
    completed = paths[0].stat()
    # 中断期间若目标发生变化，不能仅凭文件存在判断成败或直接覆盖。
    conflict = b"independently created"
    with paths[1].open("xb") as f:
        f.write(conflict)
    second = Client(executable, home)
    try:
        row, = second.call("session.list")["sessions"]
        assert row["interrupted"] and row["uncertain"] == [str(paths[1])]
        snapshot = second.call("session.snapshot", **job)
        remaining = ["cancelled" if key in started else "pending" for key in ids[2:]]
        assert [snapshot["states"][key] for key in ids] == ["success", "uncertain", *remaining]
        done = second.job("batch.resume", feature, **job, mode="resume")
        assert [record["entry_id"] for record in done] == ids[2:]
        assert paths[1].read_bytes() == conflict
    finally:
        second.close()
    # 移走本次测试生成的冲突文件。下次启动应只补齐原序号 2。
    paths[1].rename(home / "用户文件")
    third = Client(executable, home)
    try:
        row, = third.call("session.list")["sessions"]
        assert not row["uncertain"] and row["counts"]["success"] == 3
        tail, = third.job("batch.resume", feature, session_id=job["session_id"],
                          job_id=row["job_id"], mode="resume")
        assert tail["entry_id"] == ids[1]
        row, = third.call("session.list")["sessions"]
        assert not row["interrupted"] and row["counts"]["success"] == 4
        orders = []
        for job_id in row["jobs"]:
            events = third.call("job.replay", job_id=job_id)["events"]
            for event in events:
                if event["type"] != "succeeded":
                    continue
                payload = event["payload"]
                orders.append(payload["order"])
                result = third.call("result.open", feature_id=feature, session_id=row["session_id"],
                                    job_id=job_id, entry_id=event["entry_id"], artifact="main",
                                    output_version=payload["output_version"], viewport={"max_size": 200})
                assert (result["width"], result["height"]) == (1728, 1330)
        assert orders == [1, 3, 4, 2]
    finally:
        third.close()
    after = paths[0].stat()
    assert (completed.st_ino, completed.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
    assert [p.read_bytes() for p in files] == original
    assert (home / "用户文件").read_bytes() == conflict
    assert set(paths[0].parent.iterdir()) == set(paths) | set(staged)
    assert all(path.read_bytes() == data for path, data in staged.items())
    print(level, "强制中断后保留首张，跳过冲突项，按 1、3、4、2 完成。四份成片回读通过，原件和冲突文件未变。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", nargs="?", type=Path, help="冻结引擎路径，省略时使用源码")
    args = parser.parse_args()
    for level in ("off", "standard"):
        with tempfile.TemporaryDirectory(prefix="PixelFlow batch ") as temp:
            recovery(args.executable.resolve() if args.executable else None, Path(temp).resolve(), level)
