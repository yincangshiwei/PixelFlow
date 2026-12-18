"""在目标系统本机组装 Electron、只读页面与独立引擎。每次创建新目录。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from engine.adapters.paths import io_path
from tools.release.origin import AuthorRelease

DESKTOP = ROOT/"desktop"
ELECTRON = DESKTOP/"node_modules/electron/dist"
HERE = Path(__file__).resolve().parent
NATIVE = {"win32":"win","linux":"linux","darwin":"mac"}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def sha256_manifest(base, files):
    return "".join(f"{digest(file)}  {file.relative_to(base).as_posix()}\n" for file in sorted(files))


def launch(*command, cwd=ROOT, **extra):
    print(">", *command, flush=True)
    subprocess.run(list(map(str,command)),cwd=cwd,check=True,
                   env={**os.environ,"PYTHONUTF8":"1",**extra})


def json_read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def python_notices(engine):
    """随引擎保留冻结时的依赖版本和许可，复用引擎时也使用同一份说明。"""
    dest = engine/"licenses"
    dest.mkdir()
    python_dir = Path(sys.base_prefix)
    python_license = next((file for file in (
        python_dir/"LICENSE.txt",python_dir/"LICENSE",
        Path(os.__file__).parent/"LICENSE.txt") if file.is_file()),None)
    if python_license is None:
        raise FileNotFoundError("找不到当前 Python 的 LICENSE.txt")
    shutil.copyfile(python_license,dest/"Python.txt")
    versions = ["Python "+platform.python_version()]
    # NumPy 的完整许可证树已由 PyInstaller 的 hook 收集到 _internal。
    for name in ("Pillow","numpy","rawpy","python-docx","python-pptx","pypdf","reportlab",
                 "openpyxl","et_xmlfile","lxml","charset-normalizer","typing_extensions",
                 "xlsxwriter","PyInstaller"):
        package = distribution(name)
        versions.append(f"{package.name} {package.version}")
        if name=="numpy" and any((engine/"_internal").glob("numpy-*.dist-info/licenses/LICENSE*")):
            continue
        files = [f for f in package.files or () if f.parts[0].endswith(".dist-info") and
                 f.name.upper().startswith(("LICENSE","LICENCE","COPYING","NOTICE","COPYRIGHT"))]
        if not files:
            raise FileNotFoundError("依赖包内未找到许可文件 "+name)
        for i, file in enumerate(files,1):
            shutil.copyfile(file.locate(),dest/f"{name}-{i}-{file.name}")
    (dest/"versions.txt").write_text("\n".join(versions)+"\n",encoding="utf-8")


def build_pixels(engine, rustc):
    if sys.platform!="win32" or platform.machine().lower() not in ("amd64","x86_64"):
        raise RuntimeError("可选像素库当前只在 Windows x64 构建")
    compiler = shutil.which(str(rustc))
    if not compiler:
        raise FileNotFoundError("未找到指定的 Rust 编译器")
    compiler = Path(compiler).resolve()
    env_path = os.pathsep.join([str(compiler.parent),os.environ["PATH"]])
    # 官方 standalone GNU 组件将对应的 gcc 放在 self-contained 目录。
    linker = compiler.parent.parent/"lib/rustlib/x86_64-pc-windows-gnu/bin/self-contained"
    if (linker/"x86_64-w64-mingw32-gcc.exe").is_file():
        env_path = str(linker)+os.pathsep+env_path
    dest = engine.parent/"rust"
    dest.mkdir()
    output = dest/"pixels.dll"
    launch(compiler,"--version",PATH=env_path)
    launch(compiler,"--edition=2021","-O","-C","strip=symbols","-C","panic=abort",
           "--crate-type","cdylib",ROOT/"native/pixels.rs","-o",output,cwd=dest,PATH=env_path)
    launch(sys.executable,"-B","-c","import sys; from core.rust_pixels import RustPixels; RustPixels(sys.argv[1])",
           output)
    bundled = engine/"_internal/pixelflow_native"
    bundled.mkdir()
    shutil.copyfile(output,bundled/"pixels.dll")
    sysroot = Path(subprocess.check_output([compiler,"--print","sysroot"],env={**os.environ,"PATH":env_path},
                                            text=True,encoding="utf-8").strip())
    docs = sysroot/"share/doc/rust"
    notices = engine/"licenses"/"rust"
    notices.mkdir(parents=True)
    for filename in ("COPYRIGHT","COPYRIGHT-library.html","LICENSE-APACHE","LICENSE-MIT"):
        source = docs/filename
        if source.is_file():
            shutil.copyfile(source,notices/filename)
        else:
            print("未找到可选 Rust 组件说明",source,flush=True)
    version = subprocess.check_output([compiler,"--version"],env={**os.environ,"PATH":env_path})
    (notices/"version.txt").write_bytes(version)


def build_engine(temp,rustc=None):
    if sys.version_info[:2] != (3,12):
        raise RuntimeError("请使用与引擎依赖匹配的本机 Python 3.12")
    launch(sys.executable,"-m","PyInstaller","--log-level","WARN","--distpath",temp/"service",
           "--workpath",temp/"work",HERE/"engine.spec",
           PYINSTALLER_CONFIG_DIR=str(ROOT/"build/pyinstaller-cache"))
    engine = temp/"service/pixelflow-engine"
    python_notices(engine)
    if rustc:
        build_pixels(engine,rustc)
    return engine


def resources(dest, engine, product, pkg, tag):
    # 深层依赖（如 NumPy 的许可树）在较长的检出路径下会超过 MAX_PATH。
    dest, engine = io_path(dest,tree=True), io_path(engine,tree=True)
    engine_exe = "pixelflow-engine.exe" if os.name=="nt" else "pixelflow-engine"
    if not (engine/engine_exe).is_file() or not (engine/"_internal/contracts/requests.json").is_file():
        raise ValueError("独立引擎目录缺少可执行文件或契约")
    if digest(engine/"_internal/contracts/requests.json") != digest(ROOT/"contracts/requests.json"):
        raise ValueError("独立引擎契约版本过期，请重新构建")
    bad = ("pyside6","pyqt6","shiboken6","torch","presets","models","config_yh.py","editions.local.json",
           "nvngx.dll","renodx-dlss5.addon64","nvngx_dlss.dll","nvngx_dlssnr.dll","pytorch_model.bin")
    for p in engine.rglob("*"):
        if p.name.lower() in bad or p.suffix.lower() in (".safetensors",".pt",".pth",".ckpt",".onnx"):
            raise ValueError("发现不应随桌面版分发的文件 "+p.name)
    shutil.copytree(engine,dest/"engine",symlinks=True)
    app = dest/"app"
    (app/"dist").mkdir(parents=True)
    data = DESKTOP/"dist"
    for file in ("main.mjs","preload.cjs","product.json"):
        shutil.copyfile(data/file,app/"dist"/file)
    shutil.copytree(data/"renderer",app/"dist/renderer")
    # 顶层 LICENSE 属于 Electron。应用自己的许可与应用清单一同分发。
    shutil.copyfile(ROOT/"LICENSE",app/"LICENSE")
    public = {key:pkg[key] for key in ("version","type","main","name")}
    public.update(productName=product["NAME"]+" Desktop",build=tag,license="SEE LICENSE IN LICENSE")
    (app/"package.json").write_text(json.dumps(public,ensure_ascii=False,indent=2),encoding="utf-8")
    shutil.copyfile(ROOT/"resources/CHANGELOG.md",dest/"CHANGELOG.md")
    # 保留 PyInstaller 收集的直接/间接依赖声明，额外携带前端生产依赖许可。
    licenses = dest/"licenses"
    licenses.mkdir()
    for name in ["vue","@lucide/vue","@vue/runtime-core","@vue/runtime-dom","@vue/shared","@vue/reactivity"]:
        source = DESKTOP/"node_modules"/name
        license_file = next(source.glob("LICENSE*"),None)
        if license_file is None:
            raise RuntimeError("缺少前端依赖许可 "+name)
        shutil.copyfile(license_file,licenses/(name.replace("/","-")+".txt"))


def replace_windows_icon(exe):
    # Electron 的图标通常在 1033 语言资源下。只写中性资源会留下旧图标，
    # Windows 可按当前语言选中它。保留原组 ID，逐语言替换整组及每幅图。
    from PyInstaller.utils.win32 import icon, winresource
    groups = winresource.get_resources(str(exe), [icon.RT_GROUP_ICON]).get(icon.RT_GROUP_ICON)
    if not groups:
        raise ValueError("Electron 程序缺少图标组")
    source = icon.IconFile(str(ROOT/"resources/app.ico"))
    group = source.grp_icon_dir() + source.grp_icondir_entries(1)
    handle = icon.win32api.BeginUpdateResource(str(exe), False)
    try:
        for name, languages in groups.items():
            for lang in languages:
                icon.win32api.UpdateResource(handle, icon.RT_GROUP_ICON, name, group, lang)
                for index, data in enumerate(source.images, 1):
                    icon.win32api.UpdateResource(handle, icon.RT_ICON, index, data, lang)
    except Exception:
        icon.win32api.EndUpdateResource(handle, True)
        raise
    icon.win32api.EndUpdateResource(handle, False)


def icon_and_version(exe, product):
    from PyInstaller.utils.win32 import versioninfo as vi
    replace_windows_icon(exe)
    value = tuple(map(int,product["VERSION"].split("-")[0].split(".")))+(0,)
    strings = {"FileDescription":product["TITLE"],"CompanyName":product["COPYRIGHT"],
               "ProductName":product["NAME"]+" Desktop","FileVersion":product["VERSION"],
               "ProductVersion":product["VERSION"],"OriginalFilename":exe.name,"InternalName":exe.stem}
    block = vi.StringTable("080404B0",[vi.StringStruct(k,v) for k,v in strings.items()])
    info = vi.VSVersionInfo(ffi=vi.FixedFileInfo(filevers=value,prodvers=value), kids=[
        vi.StringFileInfo([block]),vi.VarFileInfo([vi.VarStruct("Translation",[2052,1200])])])
    vi.write_version_info_to_executable(str(exe), info)
    from PyInstaller.utils.win32.winutils import update_exe_pe_checksum
    update_exe_pe_checksum(str(exe))


def ensure_electron(version):
    """首次直接打包时，用锁定的 Electron 包准备对应平台的运行文件。"""
    package = ELECTRON.parent / "package.json"
    if not package.is_file() or json_read(package).get("version") != version:
        raise ValueError("请先在仓库根目录运行 npm.cmd --prefix desktop ci")
    binary = ELECTRON / {
        "win32": "electron.exe", "darwin": "Electron.app/Contents/MacOS/Electron",
        "linux": "electron",
    }[sys.platform]
    installed = ELECTRON / "version"
    if not installed.is_file() or not binary.is_file():
        # npm ci 只安装了 JS 包时，首次启动与直接构建使用相同的下载和校验逻辑。
        launch("node", package.parent / "install.js", cwd=DESKTOP)
    if (not binary.is_file() or not installed.is_file()
            or installed.read_text(encoding="utf-8").strip().removeprefix("v") != version):
        raise ValueError("请核对本机 Electron 和工程版本")


def build(args):
    system = NATIVE[sys.platform]
    arch = {"amd64":"x64","x86_64":"x64","arm64":"arm64","aarch64":"arm64"}.get(platform.machine().lower())
    if not arch or arch=="arm64" and system!="mac" or sys.maxsize<2**32:
        raise ValueError("请使用 Windows/Linux x64 或 macOS arm64/x64 原生环境")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,24}",args.tag):
        raise ValueError("构建标记仅支持字母、数字、点、下划线及短横线")
    if args.recipient and not args.author_sign:
        raise ValueError("--recipient 仅用于作者签名发行")
    if args.edition != "standard" and not args.author_sign:
        raise ValueError("定制发行需要作者书面授权并使用 --author-sign 签名")
    if args.author_sign and system != "win":
        raise ValueError("作者发行签名目前支持 Windows x64")
    author = AuthorRelease(args.edition, args.recipient) if args.author_sign else None
    pkg = json_read(DESKTOP/"package.json")
    ensure_electron(pkg["devDependencies"]["electron"])
    launch("node","contracts/generate.mjs","--check")
    launch("npm.cmd" if os.name=="nt" else "npm","run","build",cwd=DESKTOP,PF_EDITION=args.edition,
           PF_RELEASE_ID=author.release_id if author else "")
    product = json_read(DESKTOP/"dist/product.json")
    name = product["NAME"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,38}",name):
        raise ValueError("请核对应用文件名")
    if product["VERSION"]!=pkg["version"] or not re.fullmatch(r"\d+\.\d+\.\d+(-[a-z0-9.]+)?",pkg["version"]):
        raise ValueError("桌面版版本不匹配")
    tag = f'{name}-{pkg["version"]}-{system}-{arch}'+("-"+args.tag if args.tag!="release" else "")
    work = ROOT/"build"
    work.mkdir(exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="native-",dir=work))
    print("本机构建目录",temp,flush=True)
    engine = args.engine.resolve() if args.engine else build_engine(temp,args.rustc)
    out = args.dest.resolve()/tag
    if out.exists():
        raise FileExistsError(f"目标已存在，请使用新的 --tag 保存构建 {out}")
    out.mkdir(parents=True)
    app = out/(name+".app" if system=="mac" else name)
    if system=="mac":
        shutil.copytree(ELECTRON/"Electron.app",app,symlinks=True,ignore=shutil.ignore_patterns("default_app.asar"))
        dest = app/"Contents/Resources"
        for file in ("LICENSE","LICENSES.chromium.html"):
            if (ELECTRON/file).is_file():
                shutil.copyfile(ELECTRON/file,dest/file)
    else:
        shutil.copytree(io_path(ELECTRON,tree=True),io_path(app,tree=True),symlinks=True,
                        ignore=shutil.ignore_patterns("default_app.asar"))
        dest = app/"resources"
        exe = app/(name+(".exe" if system=="win" else ""))
        (app/("electron.exe" if system=="win" else "electron")).rename(exe)
        if system=="win":
            icon_and_version(exe,product)
    resources(dest,engine,product,pkg,tag)
    if system=="win":
        from windows import package
        package(io_path(app,tree=True),out,temp,tag,product,args.windows_certificate,author)
    elif system=="mac":
        from unix import mac
        mac(app,out,temp,tag,product,arch,args.identity,args.notary_profile)
    else:
        from unix import linux
        linux(app,out,temp,tag,product)
    artifacts = [p for p in out.iterdir() if p.is_file()]
    (out/"SHA256SUMS.txt").write_text(sha256_manifest(out,artifacts),encoding="utf-8")
    if author:
        author.sign(product, out, artifacts, "artifacts")
        author.archive(io_path(app,tree=True), out)
    print("构建完成",out,flush=True)
    for file in artifacts:
        print(file.name,file.stat().st_size,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group()
    source.add_argument("--engine",type=Path,help="复用本机已冻结的 pixelflow-engine 文件夹")
    source.add_argument("--rustc",type=Path,help="可选。用指定的 rustc 构建 Windows x64 透明像素库，省略时使用 NumPy")
    parser.add_argument("--dest",type=Path,default=ROOT/"dist/desktop")
    parser.add_argument("--tag",default="release")
    parser.add_argument("--edition",default="standard",help="私有发行配置中的标识，默认 standard 只读取公开配置")
    parser.add_argument("--author-sign",action="store_true",help="由当前 Windows 账户签发应用清单和发行收据")
    parser.add_argument("--recipient",help="仅保存在作者电脑上的交付编号，建议使用不含个人信息的内部编号")
    parser.add_argument("--windows-certificate",help="显式指定本机代码签名证书的 SHA1 指纹并通过 signtool 签名")
    parser.add_argument("--identity",help="macOS Developer ID Application 证书名，省略时仅作本地 ad hoc 签名")
    parser.add_argument("--notary-profile",help="明确请求提交公证时才传入已配置的钥匙串配置名")
    build(parser.parse_args())
