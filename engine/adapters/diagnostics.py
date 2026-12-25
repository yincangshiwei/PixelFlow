"""进程内诊断与用户任务日志分开。支持运行中查看，限制长期占用。"""
import logging
import stat
from logging.handlers import RotatingFileHandler
from pathlib import Path
from core.diagnostics import safe_text


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # 包括 traceback 末尾的异常和第三方库输出的请求地址。
        return safe_text(super().format(record), 100_000)


class _DiagnosticFile(RotatingFileHandler):
    def handleError(self, record):
        # 即使目录不可写、磁盘已满或文件被占用，也不把原始参数回显到 stderr。
        pass

    def _check_path(self):
        path = Path(self.baseFilename)
        path.parent.mkdir(exist_ok=True, parents=True)
        if path.parent.is_symlink() or path.parent.is_junction():
            raise OSError("日志目录不能是链接")
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink > 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise OSError("日志必须是独立的普通文件")

    def _open(self):
        self._check_path()
        return super()._open()

    def doRollover(self):
        self._check_path()
        super().doRollover()


def configure_diagnostics(data_dir: Path, maintenance=False):
    directory = data_dir / "logs"
    formatter = SafeFormatter("%(asctime)s %(levelname)s %(threadName)s %(name)s %(message)s")

    def attach(logger, name, mib, backups, level):
        # 延迟创建目录和打开文件，日志故障留给 handler 处理。
        handler = _DiagnosticFile(directory / name, maxBytes=mib * 1024 * 1024, backupCount=backups,
                                  encoding="utf-8", errors="backslashreplace", delay=True)
        handler.setFormatter(formatter)
        handler.setLevel(level)
        logger.addHandler(handler)
        logger.setLevel(level)
        return handler

    file = attach(logging.getLogger(), "maintenance-debug.log" if maintenance else "app.log",
                  4, 4, logging.WARNING)
    attach(logging.getLogger("engine"), "maintenance-trace.log" if maintenance else "debug.log",
           8, 2, logging.DEBUG)
    if not maintenance:
        models = logging.getLogger("engine.models")
        models.propagate = False
        attach(models, "models.log", 4, 2, logging.DEBUG)
    return file
