"""在独立临时目录验证长路径和输出权限。不使用现有素材、用户设置或输出目录。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

from PIL import Image

from frozen import Client


def fixture_path(path):
    # 验收机可能禁用了全局长路径策略。仅创建和断言夹具时使用扩展路径，
    # 引擎接收和返回的均为用户在窗口中看到的普通盘符路径。
    if os.name != "nt":
        return path
    if str(path).startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + str(path)[2:])
    return Path("\\\\?\\" + str(path))


def example(source):
    path = Path(__file__).resolve().parents[2] / "docs/examples/抠图留档与并行压缩.pixelflow.json"
    flow = json.loads(path.read_text(encoding="utf-8-sig"))
    flow["nodes"][0]["params"]["path"] = str(source)
    flow["nodes"][1]["params"]["enable_matting"] = False
    return flow


def denied(client, home, args, source):
    target = home / "临时只读"
    target.mkdir()
    previous = target.stat().st_mode
    if os.name == "nt":
        command = [str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe"), str(target)]
        # 只对本轮创建的空目录禁用新增文件和子目录。无继承、无递归。
        subprocess.run([*command, "/deny", "*S-1-1-0:(WD,AD)"], check=True, capture_output=True)
    else:
        target.chmod(0o500)
    try:
        try:
            (target / "control").touch(exist_ok=False)
        except PermissionError:
            pass
        else:
            raise AssertionError("测试目录未实际限制写入，不能据此判定通过")
        for sub in (False, True):
            policy = dict(mode="custom", root_dir=str(target), auto_subfolder=sub)
            error = client.call("output.plan", expect_error=True, **args, policy=policy)
            assert "无写入权限" in error["message"] and str(target) in error["message"], error
        error = client.call("workflow.plan", expect_error=True, flow=example(source), desktop=str(target), concurrency=1)
        assert "无写入权限" in error["message"] and "透明图处理" in error["message"], error
        assert not list(target.iterdir())
        print("现有目录和新建子目录均在规划时拦截，工作流准确报告节点。")
    finally:
        if os.name == "nt":
            subprocess.run([*command, "/remove:d", "*S-1-1-0"], check=True, capture_output=True)
        else:
            target.chmod(previous)


def smoke(executable, home, check_permissions, *, local_unc=False):
    folder = home / "长路径"
    if local_unc:
        if os.name != "nt" or len(home.drive) != 2 or not home.drive.endswith(":"):
            raise SystemExit("本机共享验收需要 Windows 本地临时目录")
        # 只访问本机同一临时目录，不创建共享，不连接外部机器，不请求凭据。
        name = uuid4().hex
        (home / name).write_text(name, encoding="ascii")
        unc = Path("\\\\localhost\\" + home.drive[0] + "$") / home.relative_to(home.anchor)
        try:
            assert (unc / name).read_text(encoding="ascii") == name
        except OSError as exc:
            raise SystemExit(f"本机未提供当前用户可用的回环共享，系统错误码 {exc.winerror}") from exc
        folder = unc / "长路径"
    while len(str(folder)) < 300:
        folder = folder / "产品素材 甲组-Assets 0123456789"
    source = folder / "输入"
    fixture_path(source).mkdir(parents=True)
    sample = source / "原图.png"
    with Image.new("RGB", (300, 200), (4, 66, 123)) as image:
        image.save(fixture_path(sample))
    client = Client(executable, home)
    try:
        imported = client.call("import.add", paths=[str(sample)])
        assert not imported["skipped"], imported
        entry, = imported["entries"]
        assert entry["path"] == str(sample)
        args = dict(feature_id="transparent_image", schema_version=1, entry_ids=[entry["entry_id"]],
                    options={"enable_layout": False})
        plan = client.call("output.plan", **args, policy={"mode": "custom", "root_dir": str(folder / "成片")})
        target = Path(plan["targets"][0]["path"])
        assert target.is_relative_to(folder / "成片") and not fixture_path(target.parent).exists()
        record, = client.job("batch.start", args["feature_id"], plan_id=plan["plan_id"])
        preview = client.call("result.open", **record)
        assert (preview["width"], preview["height"]) == (300, 200)
        with Image.open(fixture_path(target)) as output:
            assert output.getpixel((100, 80))[:3] == (4, 66, 123)
        print(f"导入路径 {len(str(sample))} 字符，输出路径 {len(str(target))} 字符，已核对实际像素和回读。")
        if check_permissions:
            denied(client, home, args, source)
        meta = client.call("metadata.read", entry_id=entry["entry_id"], source_version=entry["source_version"])
        assert meta["_load_path"] == str(sample)
        client.call("runtime.update", patch={"placeholder": True})
        for feature, options in [
            ("basic_process", {"enable_rename": True, "prefix": "副本"}),
            ("metadata_edit", {"fields": {"title": {"enabled": True, "value": "成片"}}}),
            ("image_overlay", {"elements": [{"type": "image", "asset": str(sample), "width": 25, "height": 25}]}),
            ("upscale", {}),
            ("img2doc", {"format": "PDF"}),
        ]:
            policy = dict(mode="custom", root_dir=str(folder / feature))
            plan = client.call("output.plan", feature_id=feature, options=options, schema_version=1,
                               entry_ids=[entry["entry_id"]], policy=policy)
            result, = client.job("batch.start", feature, plan_id=plan["plan_id"])
            assert client.call("result.open", **result)["pixel_width"] > 0
        plan = client.call("workflow.plan", flow=example(source), desktop=str(folder / "流程"), concurrency=2)
        assert len(plan["outputs"]) == 3 and all(Path(p).is_relative_to(folder / "流程") for p in plan["outputs"])
        assert len(client.job("workflow.start", plan_id=plan["plan_id"])) == 3
        print("长路径下六项功能及并行工作流通过，放大使用开发占位。")
    finally:
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", nargs="?", type=Path, help="冻结引擎路径，省略时使用源码")
    parser.add_argument("--check-permissions", action="store_true", help="对新建临时子目录短暂禁止写入并还原")
    parser.add_argument("--local-unc", action="store_true", help="通过已存在的本机回环共享访问相同的临时文件")
    args = parser.parse_args()
    parent = Path(tempfile.gettempdir()).resolve()
    with tempfile.TemporaryDirectory(prefix="PixelFlow output ", dir=fixture_path(parent)) as temp:
        smoke(args.executable.resolve() if args.executable else None, parent / Path(temp).name,
              args.check_permissions, local_unc=args.local_unc)
