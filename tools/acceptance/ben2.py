"""使用已有匹配版本的依赖和权重，在独立目录验证真实 Worker，不写旧环境。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def prepare(home, python, libraries, weights, model="ben2"):
    from engine.bootstrap import configure
    from engine.adapters.state import atomic_json
    configure(home)
    assert model in {"ben2", "ben3"}
    assert (weights/("ben3.safetensors" if model=="ben3" else "model.safetensors")).is_file()
    assert (libraries/model).is_dir()
    if os.name != "nt" or sys.version_info[:2] != (3, 12):
        raise ValueError("该本机验收夹具需要 Windows CPython 3.12 的虚拟环境")
    venv = home / "runtime/envs" / model / ".venv"
    site = venv / "Lib/site-packages"
    site.mkdir(parents=True)
    exe = venv / "Scripts/python.exe"
    exe.parent.mkdir()
    shutil.copyfile(python, exe)
    (venv/"pyvenv.cfg").write_text(f"home = {sys.base_prefix}\ninclude-system-site-packages = false\n",
                                  encoding="utf-8")
    # 允许隔离验收环境通过自己的 .pth 复用已验证的 torch 二进制。
    (site/"verified_local.pth").write_text(f"import site; site.addsitedir({ascii(str(libraries))})\n", encoding="utf-8")
    atomic_json(home / "models/matting/matting_settings.json",
                {"default_model":model,"device":"auto","models":{model:{"custom_path":str(weights)}}})
    os.environ.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1",
                      TRANSFORMERS_OFFLINE="1", HF_HOME=str(home/"cache/hf"), TORCH_HOME=str(home/"cache/torch"))
    return exe


def sample(home):
    path = home/"样本.png"
    image = Image.new("RGB",(500,400),(233,234,230))
    draw = ImageDraw.Draw(image)
    draw.ellipse((100,320,420,356),fill="#cbcbc6")
    draw.rounded_rectangle((160,112,338,346),radius=38,fill="#ec6415")
    draw.ellipse((150,60,355,199),fill="#ff801c",outline="#c6582c",width=4)
    draw.ellipse((181,83,318,172),fill="#241817")
    draw.ellipse((208,99,246,140),fill="white")
    draw.arc((144,110,255,220),95,165,fill="white",width=6)
    image.save(path)
    return path


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--libraries", type=Path, default=ROOT/"runtime/envs/ben2/.venv/Lib/site-packages")
    args.add_argument("--weights", type=Path, default=ROOT/"models/matting/ben2")
    options = args.parse_args()
    qa = ROOT/"build/acceptance"
    qa.mkdir(parents=True,exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="ben2-",dir=qa))
    print("QA",home,flush=True)
    prepare(home,sys.executable,options.libraries.resolve(),options.weights.resolve())
    from engine.adapters.transparent import run_image
    from engine.features.transparent import normalize_options
    from engine.application.output_plan import OutputPolicy,OutputSource,plan_outputs
    from core.processors.transparent_processor import TransparentImageProcessor
    from core.matting.inference import shutdown_matting_workers

    source = sample(home)
    opts = normalize_options(dict(enable_matting=True,matting_model="ben2",keep_matting=True,canvas_w=480,canvas_h=400))
    target, = plan_outputs([OutputSource("one",str(source))],OutputPolicy("copy"),opts)
    started = time.monotonic()
    try:
        report = run_image(target,opts,processor=TransparentImageProcessor())
        with Image.open(report["matting_path"]) as layer, Image.open(report["path"]) as final:
            assert final.size == (480,400)
            assert layer.getchannel("A").getextrema()[0] < 32
            assert layer.getchannel("A").getextrema()[1] > 200
            assert final.getchannel("A").getextrema() == (255,255)
        report["seconds"] = round(time.monotonic()-started,3)
        print(json.dumps(report,ensure_ascii=False),flush=True)
        (home/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    finally:
        shutdown_matting_workers()


if __name__ == "__main__":
    main()
