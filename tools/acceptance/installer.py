"""用隔离目录验证两个 Windows 安装包，绝不注册到系统或启动工作窗口。"""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path


def verify_release(directory):
    portable, = directory.glob("*.zip")
    setup, = directory.glob("*-Setup.exe")
    expected = {portable.name, setup.name}
    for line in (directory/"SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        code, file = line.split("  ",1)
        assert file in expected,file
        expected.remove(file)
        with (directory/file).open("rb") as f:
            assert hashlib.file_digest(f,"sha256").hexdigest()==code
    assert not expected,expected
    with zipfile.ZipFile(portable) as z:
        manifest = z.read("release.sha256")
        entries = set(z.namelist())
        assert len(entries)==len(z.namelist())
        entries.remove("release.sha256")
        for line in manifest.decode("utf-8").splitlines():
            code, name = line.split("  ",1)
            assert name in entries and not Path(name).anchor and ".." not in name.split("/"),name
            entries.remove(name)
            with z.open(name) as part:
                assert hashlib.file_digest(part,"sha256").hexdigest()==code,name
        assert not entries,entries
        product = json.loads(z.read("resources/app/dist/product.json"))
        assert product["NAME"]+".exe" in z.namelist()
        assert "resources/default_app.asar" not in z.namelist()
        assert not any(n.lower().endswith((".safetensors","nvngx.dll","nvngx_dlssnr.dll","nvngx_dlss.dll",
                                            ".onnx",".ckpt",".pt",".pth","pytorch_model.bin","config_yh.py","editions.local.json"))
                       for n in z.namelist())
        fingerprint = hashlib.sha256(manifest).hexdigest()
    return setup,fingerprint,product["NAME"]+" Desktop"


def verify_deep_install(home, setup, name):
    # 让最深的依赖文件路径超过 MAX_PATH，同时保持启动器路径在常规范围内。
    folder = home / ("深" * max(1, 150-len(str(home))))
    folder.mkdir()
    (folder/".pf-install-test").write_text("isolated", encoding="ascii")
    base = folder/name
    launcher = base/"Launch.exe"
    helper = folder/"TestHelper.exe"
    def call(path, *args):
        result = subprocess.run([str(path),*args,"--test-dir="+str(folder)],cwd=folder,
                                capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=120)
        assert result.returncode == 0, result.stderr.decode("utf-8","replace")
    call(setup)
    call(launcher, "--verify")
    # 没开启系统长路径支持时，Python 的 rglob 可能跳过超长路径。
    # 读取安装器刚验证过的清单，逐项核对真实文件，使用扩展路径访问。
    slot, = (base/"versions").iterdir()
    files = [slot/line[66:] for line in (slot/"release.sha256").read_text(encoding="utf-8").splitlines()]
    longest = max(len(str(f)) for f in files)
    extended = ("\\\\?\\UNC\\" + str(slot)[2:]) if str(slot).startswith("\\\\") else ("\\\\?\\" + str(slot))
    assert all((Path(extended)/f.relative_to(slot)).is_file() for f in files)
    assert longest > 260, longest
    markers = [base/d/"示例" for d in ("runtime", "models", "workspace")]
    for marker in markers:
        marker.parent.mkdir()
        marker.write_bytes(b"preserve")
    helper.write_bytes(launcher.read_bytes())
    call(helper,"--uninstall")
    assert not launcher.exists() and all(m.read_bytes()==b"preserve" for m in markers)
    call(setup)
    call(launcher,"--verify")
    assert all(m.read_bytes()==b"preserve" for m in markers)
    call(helper,"--uninstall")
    print(f"✓ {longest} 字符路径安装、校验、卸载、重装均保留环境、模型和工作区",flush=True)


def run(home,previous,current):
    old,k1,name = verify_release(previous)
    new,k2,latest = verify_release(current)
    assert name==latest and k1!=k2
    def call(path, *args, ok=True, interrupt=False, expected_error=None):
        p = subprocess.Popen([str(path),*args,"--test-dir="+str(home)],cwd=home,stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            if interrupt:
                staging = home/name/"versions"/k2[:16]
                deadline = time.monotonic()+70
                while time.monotonic()<deadline and p.poll() is None:
                    if (staging/".installing").exists() and len(list(staging.iterdir()))>=4:
                        p.kill()
                        p.wait(10)
                        return
                    time.sleep(.01)
                raise AssertionError("未能在暂存阶段注入中断")
            stdout,err = p.communicate(timeout=110)
            assert (p.returncode==0) is ok,(p.returncode,stdout,err.decode("utf-8","replace"))
            if expected_error:
                assert p.returncode==1 and expected_error in err.decode("utf-8"),(p.returncode,err)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(15)

    base = home/name
    active = base/"active.txt"
    def keys():
        return active.read_text(encoding="utf-8").splitlines()
    extra=home/"presets"/"原预设.json"
    extra.parent.mkdir()
    extra.write_bytes(b'{"version":1}')
    launcher = base/"Launch.exe"
    call(old,ok=False)
    assert not base.exists()
    (home/".pf-install-test").write_text("isolated",encoding="ascii")
    call(old)
    assert keys()==[k1]
    call(launcher,"--verify")
    call(launcher,"--rollback",ok=False)
    print("✓ 两份 ZIP、Setup 摘要验证，首次安装，拒绝无上版回退",flush=True)
    call(new,interrupt=True)
    assert keys()==[k1]
    call(launcher,"--verify")
    print("✓ 进程在解压中断后仍可核验原版本",flush=True)
    call(new)
    assert keys()==[k2,k1]
    call(launcher,"--verify")
    call(new)
    assert keys()==[k2,k1]
    assert len(list((base/"versions").iterdir()))==2
    print("✓ 恢复未完成的解包，升级与重复安装",flush=True)
    mark=base/"versions"/k1[:16]/"resources/app/dist/product.json"
    original=mark.read_bytes()
    mark.write_bytes(b"unexpected")
    call(launcher,"--rollback",ok=False)
    assert keys()==[k2,k1]
    mark.write_bytes(original)
    call(launcher,"--rollback")
    assert keys()==[k1,k2]
    call(launcher,"--verify")
    call(launcher,"--rollback")
    assert keys()==[k2,k1]
    print("✓ 回退前检测内容变动，旧版与新版可来回切换",flush=True)
    # 从外部启动隔离卸载，避免 Windows 锁住正在运行的启动器。
    helper=home/"TestHelper.exe"
    helper.write_bytes(launcher.read_bytes())
    user=base/"versions"/k1[:16]/"用户新增.txt"
    user.write_bytes(b"keep")
    latest_user=base/"versions"/k2[:16]/"用户备注.txt"
    latest_user.write_bytes(b"local")
    changed=base/"versions"/k2[:16]/"resources/CHANGELOG.md"
    changed.write_bytes(b"edited locally")
    call(helper,"--uninstall")
    assert not launcher.exists() and not active.exists() and not mark.exists()
    assert extra.read_bytes()==b'{"version":1}' and user.read_bytes()==b"keep"
    assert latest_user.read_bytes()==b"local" and changed.read_bytes()==b"edited locally"
    print("✓ 卸载保留原预设和外加文件，无注册表、快捷方式改动",flush=True)
    # 已被编辑的程序文件不能悄悄覆盖。用户自行另存后，允许在保留备注的情况下重装。
    call(new,ok=False,expected_error="保留的同名文件")
    assert changed.read_bytes()==b"edited locally" and not active.exists()
    saved=home/"手动另存的版本记录.md"
    changed.rename(saved)
    call(new)
    assert keys()==[k2] and latest_user.read_bytes()==b"local" and user.read_bytes()==b"keep"
    call(launcher,"--verify")
    call(helper,"--uninstall")
    assert saved.read_bytes()==b"edited locally" and latest_user.read_bytes()==b"local"
    assert not launcher.exists() and not active.exists()
    print("✓ 卸载后重装保护用户更改，同名冲突解除后恢复正常安装",flush=True)
    user.rename(home/user.name)
    latest_user.rename(home/latest_user.name)
    call(new)
    call(helper,"--uninstall")
    assert not base.exists(),base
    assert extra.read_bytes()==b'{"version":1}' and (home/user.name).read_bytes()==b"keep"
    print("✓ 移走额外文件后，卸载清理空的版本目录和归属标记",flush=True)
    verify_deep_install(home,new,latest)


if __name__=="__main__":
    if os.name!="nt":
        raise SystemExit("需要 Windows x64")
    parser=argparse.ArgumentParser()
    parser.add_argument("previous",type=Path)
    parser.add_argument("current",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="PF 升级 ") as temp:
        run(Path(temp).resolve(),args.previous.resolve(),args.current.resolve())
