# -*- mode: python ; coding: utf-8 -*-
"""由当前平台的 Python 3.12 打包命令行服务，保留标准输入输出。"""
from pathlib import Path
import sys

root = Path(SPECPATH).resolve().parents[1]
matting = root/"core"/"matting"
data = [(str(root/"contracts/requests.json"),"contracts"),
        (str(root/"core/upscale/imagesr_worker.py"),"core/upscale"),
        (str(matting/"model_registry.py"),"core/matting")]
data += [(str(f),"core/matting/workers") for f in (matting/"workers").glob("*.py")]
a = Analysis([str(root/"engine/__main__.py")],pathex=[str(root)],datas=data,
             hiddenimports=["rawpy","PIL.ImageCms","PIL.ImageFont","PIL.ImageDraw",
                            "core.upscale.bundle_installer","core.runtime.env_manager"],
             excludes=["PySide6","PyQt5","PyQt6","shiboken6","torch","transformers","onnxruntime"])
pyz = PYZ(a.pure)
program = EXE(pyz,a.scripts,[],exclude_binaries=True,name="pixelflow-engine",
              console=True,upx=False,strip=False,
              icon=str(root/"resources/app.ico") if sys.platform=="win32" else None)
coll = COLLECT(program,a.binaries,a.datas,strip=False,upx=False,name="pixelflow-engine")
