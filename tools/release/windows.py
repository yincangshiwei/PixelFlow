"""Windows x64 免管理员安装器和 ZIP。只在明确传入证书时签名。"""
from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from pathlib import Path

from build_desktop import HERE, ROOT, launch, digest, sha256_manifest


def sign(file, certificate):
    if not certificate:
        return
    if not re.fullmatch(r"[A-Fa-f0-9]{40}",certificate):
        raise ValueError("请指定代码签名证书指纹")
    tool = shutil.which("signtool.exe")
    if not tool:
        raise FileNotFoundError("请先从 Windows SDK 开发者命令行启动构建")
    launch(tool,"sign","/fd","SHA256","/sha1",certificate,str(file))
    launch(tool,"verify","/pa",str(file))


def package(app, out, temp, tag, product, certificate, author=None):
    cc = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    config = temp/"Build.cs"
    icon = ROOT/"resources/app.ico"
    assets = [(HERE/"InstallerWindow.xaml","InstallerWindow.xaml"),
              (ROOT/"LICENSE","PixelFlow.License"), (icon,"app.ico"),
              (ROOT/"resources/installer/aperture.jpg","aperture.jpg")]
    wpf = cc.parent/"WPF"
    common = [cc,"/nologo","/target:winexe","/optimize+","/platform:x64","/codepage:65001",
              "/reference:System.Windows.Forms.dll","/reference:System.IO.Compression.dll",
              "/reference:Microsoft.CSharp.dll","/reference:System.Xaml.dll",
              *(f"/reference:{wpf/name}" for name in ("WindowsBase.dll","PresentationCore.dll","PresentationFramework.dll")),
              "/win32manifest:"+str(HERE/"WindowsHost.manifest"),"/win32icon:"+str(icon),
              *(f"/resource:{path},{name}" for path,name in assets)]
    sources = [HERE/"WindowsHost.cs",HERE/"WindowsIntegration.cs",HERE/"InstallerWindow.cs",
               HERE/"FolderPicker.cs",config]
    sign(app/(product["NAME"]+".exe"),certificate)
    sign(app/"resources/engine/pixelflow-engine.exe",certificate)
    files = sorted(p for p in app.rglob("*") if p.is_file())
    if author:
        author.sign(product, app, files, "application")
        files = sorted([*files, app/"release.origin", app/"release.origin.sig"])
    manifest = app/"release.sha256"
    manifest.write_bytes(sha256_manifest(app,files).encode("utf-8"))
    portable = out/(tag+".zip")
    with zipfile.ZipFile(portable,"x",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for path in [*files,manifest]:
            z.write(path, path.relative_to(app).as_posix())
        # 以未压缩文件逐个向上取整至 4 KiB，另计启动器资源和程序、签名、目录等余量。
        required = sum((entry.file_size+4095)//4096*4096 for entry in z.infolist())
        required += sum(path.stat().st_size for path,_ in assets) + 8*1024**2
    # 版本槽的 ID 包含清单指纹，同一版本重新构建也不会覆盖正在使用的目录。
    version = product["VERSION"]
    config.write_text(f'''
using System.Reflection;
[assembly: AssemblyTitle("{product["NAME"]} Desktop")]
[assembly: AssemblyVersion("{version.split("-")[0]}.0")]
[assembly: AssemblyInformationalVersion("{version}")]
internal static class Build {{
    internal const string Product = "{product["NAME"]}";
    internal const string Version = "{version}";
    internal const string Copyright = {json.dumps(product["COPYRIGHT"])};
    internal const long RequiredBytes = {required}L;
    internal const string Archive = "{digest(portable)}";
    internal const string Manifest = "{digest(manifest)}";
}}''',encoding="utf-8")
    launcher = temp/"Launch.exe"
    launch(*common,"/out:"+str(launcher),*sources,cwd=temp)
    sign(launcher,certificate)
    setup = out/(tag+"-Setup.exe")
    launch(*common,"/define:SETUP","/resource:"+str(portable)+",payload.zip",
           "/resource:"+str(launcher)+",Launch.exe","/out:"+str(setup),*sources,cwd=temp)
    sign(setup,certificate)
