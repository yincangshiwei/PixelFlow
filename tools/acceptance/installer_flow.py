"""用本机可信 Setup 离屏验收真实安装线程、取消及重新安装，不启动应用。"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def run(setup: Path):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    wpf = compiler.parent / "WPF"
    build = HERE.parents[1] / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="PF WPF ", dir=build) as folder:
        home = Path(folder)
        (home/".pf-install-test").write_text("isolated", encoding="ascii")
        test = home/"InstallerFlowTest.exe"
        subprocess.run([compiler, "/nologo", "/platform:x64", "/codepage:65001", "/out:"+str(test),
                        "/reference:System.Xaml.dll",
                        *(f"/reference:{wpf/name}" for name in ("WindowsBase.dll","PresentationCore.dll","PresentationFramework.dll")),
                        HERE/"InstallerFlowTest.cs"], cwd=home, check=True, timeout=60,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        result = subprocess.run([test, setup, "--test-dir="+str(home)], cwd=home, timeout=180,
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", "replace"))
        print("PASS: WPF STA worker, cancel during extraction, unchanged active version, resume and verify launcher")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("setup", type=Path, help="本机可信构建的 Setup.exe")
    run(parser.parse_args().setup.resolve(strict=True))
