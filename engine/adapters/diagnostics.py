"""进程内诊断与用户任务日志分开。支持运行中查看，限制长期占用。"""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from core.diagnostics import safe_text


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # 包括 traceback 末尾的异常和第三方库输出的请求地址。
        return safe_text(super().format(record), 100_000)


def configure_diagnostics(data_dir: Path, maintenance=False):
    directory = data_dir / "logs"
    directory.mkdir(exist_ok=True,parents=True)
    name = "maintenance-debug.log" if maintenance else "app.log"
    file = RotatingFileHandler(directory/name,maxBytes=4*1024*1024,backupCount=4,
                               encoding="utf-8",delay=True)
    file.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(threadName)s %(name)s %(message)s"))
    file.setLevel(logging.WARNING)
    root = logging.getLogger()
    root.addHandler(file)
    debug = RotatingFileHandler(directory/("maintenance-trace.log" if maintenance else "debug.log"),
                                maxBytes=8*1024*1024,backupCount=2,encoding="utf-8",delay=True)
    debug.setFormatter(file.formatter)
    debug.setLevel(logging.DEBUG)
    trace = logging.getLogger("engine")
    trace.addHandler(debug)
    trace.setLevel(logging.DEBUG)
    root.setLevel(logging.WARNING)
    return file
