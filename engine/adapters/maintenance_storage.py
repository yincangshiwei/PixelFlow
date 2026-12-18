"""维护任务只操作数据根内的固定目录。进程重启后也能辨认待还原的目录。"""
import json
import logging
import shutil
from uuid import UUID

from core.matting.model_registry import MATTING_MODELS
from .state import atomic_json
from .paths import io_path

log = logging.getLogger(__name__)


def _validate(path):
    if path.resolve() != path or path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError(f"维护目录已重定向或无效，请核对 {path}")


class MaintenanceChange:
    def __init__(self, root, job):
        self.marker = root/"runtime"/"maintenance-pending.json"
        model, action, key = job["model"], job["action"], job["id"]
        if not isinstance(model, str) or model not in MATTING_MODELS or not isinstance(key,str) or UUID(key).hex != key:
            raise ValueError("环境恢复记录无效")
        env = root/"runtime/envs"/model
        self.path = {
            "repair":env, "rebuild":env, "download":root/"models/matting"/model,
            "install_dlss":root/"runtime/upscale/dlss5", "install_uv":root/"runtime/uv",
            "install_imagesr":root/"runtime/envs/imagesr", "download_imagesr":root/"models/upscale/imagesr",
        }[action]
        self.backup = self.path.with_name(self.path.name+".backup-"+key)
        self.partial = self.path.with_name(self.path.name+".incomplete-"+key)
        self.job = {"id":key,"action":action,"model":model}
        self.had_original = False
        self.recorded = False

    @classmethod
    def pending(cls, root):
        marker = root/"runtime"/"maintenance-pending.json"
        if not marker.exists():
            return None
        if marker.resolve() != marker:
            raise ValueError("维护记录已重定向")
        data = json.loads(marker.read_text(encoding="utf-8"))
        if type(data["had_original"]) is not bool:
            raise ValueError("维护记录格式无效")
        change = cls(root,data)
        change.had_original = data["had_original"]
        change.recorded = True
        return change

    def _check_paths(self):
        for path in (self.path,self.backup,self.partial):
            _validate(path)

    def prepare(self, progress, stopped):
        self._check_paths()
        if self.marker.exists() or self.backup.exists() or self.partial.exists():
            raise ValueError("仍有未还原的环境维护记录，请重启后复核")
        self.had_original = self.path.exists()
        repair = self.job["action"] in ("repair","install_imagesr")

        def copy_file(src,dest):
            if stopped():
                # copytree 会收集 OSError 并继续处理余下文件，这里需要立即停止。
                raise RuntimeError("已取消备份")
            return shutil.copy2(src,dest)

        # 增量修复沿用原解释器路径。先复制到本次专用的备份目录，复制失败时原环境未变。
        if self.had_original and repair:
            progress(stage="backup",message="正在备份当前隔离环境")
            try:
                shutil.copytree(io_path(self.path,tree=True),io_path(self.backup,tree=True),
                                symlinks=True,copy_function=copy_file)
            except Exception:
                self._discard_copy()
                raise
        atomic_json(self.marker,{**self.job,"had_original":self.had_original})
        self.recorded = True
        if self.had_original:
            if not repair:
                self.path.rename(self.backup)
            progress(stage="backup",message=f"原目录已备份至 {self.backup}")

    def _discard_copy(self):
        # 这里只移除本次复制的临时副本。重建、下载时改名保留的原目录不走此路径。
        try:
            _validate(self.backup)
            if self.backup.exists():
                shutil.rmtree(io_path(self.backup,tree=True))
        except (ValueError,OSError):
            log.warning("临时环境备份仍保留在 %s",self.backup,exc_info=True)

    def commit(self):
        self.marker.unlink()
        self.recorded = False
        if self.job["action"] in ("repair","install_imagesr") and self.had_original:
            self._discard_copy()

    def restore(self):
        if not self.recorded:
            return ""
        self._check_paths()
        if self.had_original and not self.backup.exists():
            # 进程可能退出在记录写好、改名前，或已恢复原件、清除记录前。
            if not self.path.exists():
                raise OSError(f"找不到原目录和备份，请核对 {self.backup}")
            message = "，原目录仍在"
        else:
            if self.path.exists():
                if self.partial.exists():
                    raise OSError(f"发现额外目录，请核对 {self.partial}")
                self.path.rename(self.partial)
            if self.had_original:
                self.backup.rename(self.path)
                message = "，已恢复备份"
            else:
                message = "，未启用未完成的安装"
        self.marker.unlink()
        self.recorded = False
        return message
