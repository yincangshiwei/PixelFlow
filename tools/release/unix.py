"""macOS 原生 DMG 与 Linux tar.gz、Debian 软件包。由 build_desktop.py 调用。"""
from __future__ import annotations

import os
import plistlib
import shutil
import tarfile
from pathlib import Path

from PIL import Image
from build_desktop import ROOT, launch


def linux(app, out, temp, tag, product):
    name = product["NAME"]
    package = name.lower()+"-desktop"
    program = "/opt/"+package+"/"+name
    version = product["VERSION"].replace("-","~",1)
    with tarfile.open(out/(tag+".tar.gz"),"x:gz") as archive:
        archive.add(app,arcname=app.name)
    tree = temp/"deb"
    target = tree/"opt"/package
    shutil.copytree(app,target,symlinks=True)
    (tree/"DEBIAN").mkdir()
    (tree/"DEBIAN/control").write_text(
        f"Package: {package}\nVersion: {version}\nArchitecture: amd64\n"
        "Maintainer: PixelFlow\nSection: graphics\nPriority: optional\n"
        "Depends: libc6, libgtk-3-0, libnss3, libxss1, libasound2, libgbm1, libatk-bridge2.0-0, "
        "libdrm2, libxkbcommon0, libcups2, libxcomposite1, libxdamage1, libxrandr2, libxfixes3, "
        "libx11-6, libxcb1, libxext6, libdbus-1-3, libatspi2.0-0, libxshmfence1, ca-certificates\n"
        f"Description: {name} image processing desktop\n",encoding="utf-8")
    applications = tree/"usr/share/applications"
    icons = tree/"usr/share/icons/hicolor/256x256/apps"
    applications.mkdir(parents=True)
    icons.mkdir(parents=True)
    with Image.open(ROOT/"resources/app.ico") as ico:
        ico.convert("RGBA").resize((256,256),Image.Resampling.LANCZOS).save(icons/(package+".png"))
    (applications/(package+".desktop")).write_text(
        f"[Desktop Entry]\nType=Application\nName={name} Desktop\nExec={program}\nIcon={package}\n"
        "Categories=Graphics;Photography;\nTerminal=false\nStartupNotify=true\n",encoding="utf-8")
    dest = out/(tag+".deb")
    launch("dpkg-deb","--build","--root-owner-group",tree,dest)
    launch("dpkg-deb","--info",dest)
    extracted = temp/"unpacked"
    launch("dpkg-deb","--extract",dest,extracted)
    for program_path in (extracted/program.lstrip("/"),extracted/"opt"/package/"resources/engine/pixelflow-engine"):
        if not os.access(program_path,os.X_OK):
            raise ValueError(f"发行包缺少可执行文件 {program_path}")


def plist_edit(file, **values):
    data = plistlib.loads(file.read_bytes())
    data.update(values)
    file.write_bytes(plistlib.dumps(data))


def mac(app, out, temp, tag, product, arch, identity, profile):
    if profile and not identity:
        raise ValueError("提交公证前请签署 Developer ID")
    name = product["NAME"]
    version = product["VERSION"].split("-")[0]
    bundle = "com.pixelflow."+name.lower()+".desktop"
    contents = app/"Contents"
    exe = contents/"MacOS"/name
    (contents/"MacOS/Electron").rename(exe)
    for binary in (exe,contents/"Resources/engine/pixelflow-engine"):
        launch("lipo",binary,"-verify_arch","x86_64" if arch=="x64" else "arm64")
    with Image.open(ROOT/"resources/app.ico") as ico:
        ico.convert("RGBA").save(contents/"Resources/PixelFlow.icns",format="ICNS")
    plist_edit(contents/"Info.plist",CFBundleIdentifier=bundle,CFBundleExecutable=name,
               CFBundleName=name,CFBundleDisplayName=name+" Desktop",CFBundleIconFile="PixelFlow.icns",
               CFBundleShortVersionString=version,CFBundleVersion=version,
               LSMinimumSystemVersion="13.0",NSHumanReadableCopyright=product["COPYRIGHT"],
               LSApplicationCategoryType="public.app-category.photography")
    helpers = contents/"Frameworks"
    for helper in helpers.glob("Electron Helper*.app"):
        original = helper.stem
        title = original.replace("Electron",name,1)
        binary = helper/"Contents/MacOS"/original
        binary.rename(binary.with_name(title))
        suffix = original[len("Electron Helper"):].strip(" ()").lower()
        plist_edit(helper/"Contents/Info.plist",CFBundleName=title,CFBundleExecutable=title,
                   CFBundleDisplayName=title,CFBundleIdentifier=bundle+".helper"+("."+suffix if suffix else ""))
        if helper.name != title+".app":
            helper.rename(helper.with_name(title+".app"))
    entitlements = temp/"jit.plist"
    entitlements.write_bytes(plistlib.dumps({"com.apple.security.cs.allow-jit":True}))
    def sign(path, jit=False):
        args = ["codesign","--force","--sign",identity or "-"]
        if identity:
            args += ["--timestamp","--options","runtime"]
        if jit:
            args += ["--entitlements",entitlements]
        launch(*args,path)
    # 先签 Mach-O 文件和最深层的 framework/helper，再签宿主。保持动态库链接。
    magic = {bytes.fromhex(n) for n in ("feedface","cefaedfe","feedfacf","cffaedfe","cafebabe","bebafeca","cafebabf")}
    for file in contents.rglob("*"):
        if file.is_symlink() or not file.is_file():
            continue
        with file.open("rb") as f:
            if f.read(4) in magic:
                sign(file)
    nested = [d for d in contents.rglob("*") if not d.is_symlink() and d.is_dir()
              and d.suffix in {".framework",".app",".xpc"} and (d/"Contents/Info.plist").exists()]
    nested += [d for d in contents.rglob("*.framework") if not d.is_symlink() and (d/"Versions/Current").exists()]
    for d in sorted(set(nested),key=lambda item:-len(item.parts)):
        sign(d,d.suffix==".app")
    sign(app,True)
    launch("codesign","--verify","--deep","--strict","--verbose=2",app)
    stage = temp/"dmg"
    stage.mkdir()
    launch("ditto",app,stage/app.name)
    (stage/"Applications").symlink_to("/Applications")
    dmg = out/(tag+".dmg")
    launch("hdiutil","create","-volname",name+" Desktop","-srcfolder",stage,"-format","UDZO",dmg)
    launch("hdiutil","verify",dmg)
    if identity:
        sign(dmg)
    if profile:
        launch("xcrun","notarytool","submit",dmg,"--keychain-profile",profile,"--wait")
        launch("xcrun","stapler","staple",dmg)
        launch("xcrun","stapler","validate",dmg)
