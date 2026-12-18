"""复用安装器 C# 代码，在隔离的开始菜单、桌面目录和临时易失注册表项内验收 Windows 集成。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def run():
    if os.name != "nt":
        raise SystemExit("仅适用于 Windows")
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(prefix="PF 系统集成 ") as tmp:
        temp = Path(tmp)
        (temp / ".isolated").write_text("integration-test", encoding="ascii")
        exe = temp / "IntegrationTest.exe"
        subprocess.run([compiler, "/nologo", "/platform:x64", "/codepage:65001",
                        "/reference:Microsoft.CSharp.dll", "/out:" + str(exe),
                        HERE.parent / "release/WindowsIntegration.cs", HERE / "WindowsIntegrationTest.cs"],
                       cwd=temp, check=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        result = subprocess.run([exe], cwd=temp, timeout=60, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        # 验收程序输出 UTF-8。重定向时也保留原编码，避免 GBK 无法输出勾号。
        sys.stdout.buffer.write(result.stdout)
        result.check_returncode()


if __name__ == "__main__":
    run()
