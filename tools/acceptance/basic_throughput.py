"""普通 JPG 批次串行与默认调度对照。各批在独立进程和目录中执行。"""
import hashlib
import json
import multiprocessing
from pathlib import Path
from random import Random
from statistics import median
import sys
import tempfile
from threading import Event
from time import perf_counter
from uuid import uuid4

from PIL import Image

from memory_usage import peak_mib

ROOT = Path(__file__).resolve().parents[2]
FEATURE = "basic_process"


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def jpeg_digest(file):
    # LittleCMS 为每个新进程创建 sRGB 描述文件。只排除 ICC 头内的创建日期，
    # 其余 ICC、JPEG 压缩流以及元数据仍逐字节比较，不修改磁盘文件。
    with Image.open(file) as image:
        assert image.format == "JPEG" and image.size == (1920, 1080)
        profile = image.info["icc_profile"]
        assert profile[36:40] == b"acsp" and profile[16:20] == b"RGB "
    data = file.read_bytes()
    assert data.count(profile) == 1
    offset = data.index(profile) + 24
    return hashlib.sha256(data[:offset] + data[offset+12:]).hexdigest()


def measure(folder, sources, parallel):
    sys.path.insert(0, str(ROOT))
    from engine.interfaces.service import Engine

    events = []
    done = Event()

    def receive(message):
        # 以通过标准输出交给桌面的 JSON 类型核对日志，元组在协议中是数组。
        event = json.loads(json.dumps(message["params"]))
        events.append(event)
        if event["type"] == "finished":
            done.set()

    def call(method, **params):
        reply = engine.handle(dict(protocol_version=1, request_id=uuid4().hex, method=method, params=params))
        assert "result" in reply, reply
        return reply["result"]

    engine = Engine(folder / "data", receive)
    try:
        # 对照组只关闭调度，使用同一套引擎、日志和文件提交路径。
        if not parallel:
            engine.batches._parallel = False
        start = perf_counter()
        imported = call("import.add", paths=[str(file) for file in sources])
        ids = [entry["entry_id"] for entry in imported["entries"]]
        assert len(ids) == len(sources)
        plan = call("output.plan", feature_id=FEATURE, schema_version=1, entry_ids=ids,
                    options=dict(enable_format=True, output_format="jpg", enable_compress=True, quality=85),
                    policy=dict(mode="custom", root_dir=str(folder / "output")))
        job = call("batch.start", plan_id=plan["plan_id"])
        if not done.wait(120):
            raise TimeoutError(f"等待批次超时 {events[-1:]}")
        elapsed = (perf_counter() - start) * 1000
        peak = peak_mib()
        assert events[-1]["payload"]["status"] == "completed", events[-1]
        assert [e["seq"] for e in events] == list(range(1, 2 * len(ids) + 3))
        assert [e["entry_id"] for e in events if e["type"] == "succeeded"] == ids
        replay = call("job.replay", feature_id=FEATURE, job_id=job["job_id"], after=0)
        assert not replay["more"] and len(replay["events"]) == len(events)
        for expected, actual in zip(events, replay["events"]):
            assert expected == actual, (expected, actual)
        logs = folder / "data" / "logs" / FEATURE
        data = (logs / "jobs" / (job["job_id"] + ".jsonl")).read_bytes()
        assert [json.loads(row) for row in data.splitlines()] == events
        assert (logs / "current.log").read_bytes() == data
        assert b"".join(f.read_bytes() for f in sorted((logs / "history").glob("*.log"))) == data
        output = [jpeg_digest(Path(row["path"])) for row in plan["targets"]]
        return elapsed, events[-1]["payload"]["elapsed_ms"], peak, output
    finally:
        engine.close()


def compare(home):
    rng = Random(17)
    files = [home / f"{i:02d}.jpg" for i in range(16)]
    for file in files:
        with Image.frombytes("RGB", (1920, 1080), rng.randbytes(1920 * 1080 * 3)) as image:
            image.save(file, quality=92)
    originals = [digest(file) for file in files]
    samples = {"serial": [], "default": []}
    baseline = None
    with multiprocessing.get_context("spawn").Pool(1, maxtasksperchild=1) as pool:
        for repetition in range(5):
            for mode in (list(samples) if repetition % 2 == 0 else list(reversed(samples))):
                result = pool.apply(measure, (home / f"{mode}-{repetition}", files, mode == "default"))
                total, run, peak, hashes = result
                if baseline is None:
                    baseline = hashes
                assert originals == [digest(file) for file in files], "原图发生变化"
                assert baseline == hashes, "串行与默认调度的成片不一致"
                samples[mode].append((total, run, peak))
    return {mode: dict(zip(("total_ms", "run_ms", "peak_mib"), [round(median(x), 1) for x in zip(*rows)]))
            for mode, rows in samples.items()}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="PixelFlow JPG ") as tmp:
        print(json.dumps(compare(Path(tmp).resolve()), indent=2))
