"""为源码开发构建并校验像素库。启用时设置 PF_DEV_PIXELS=1 并重新启动引擎。"""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.release.build_desktop import compile_pixels


def build(rustc):
    dest = ROOT / "build/native"
    if dest.resolve() != dest:
        raise ValueError("开发像素库目录不能指向其他位置")
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        output, _, _ = compile_pixels(Path(tmp), rustc)
        return output.replace(dest / "pixels.dll")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rustc", default="rustc")
    print(build(parser.parse_args().rustc))
