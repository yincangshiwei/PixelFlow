"""单图工作副本。应用步骤不占用批次会话，保存只发布校验过的全尺寸成片。"""
import json
import re
from pathlib import Path
from shutil import copyfile
from uuid import uuid4

from core.image_io import is_raw_path
from engine.domain.output import OutputTarget
from .output_commit import commit_file
from .output_files import absolute_path, check_folder, file_stamp, image_format, path_key, require_writable_file
from .paths import io_path, resolved_path
from .state import atomic_json, current_version, version
from .transparent import load_source


def _ext(path):
    suffix = path.suffix.lower()[1:]
    return {"jpeg": "jpg", "tif": "tiff"}.get(suffix, suffix)


class SingleEdits:
    def __init__(self, data, materials, features):
        self.root = data / "cache" / "single"
        self.materials = materials
        self.features = features

    def base(self, entry_id, source_version, edit_id=None):
        source, = self.materials.select([entry_id])
        if source.source_version != source_version or current_version(source.path) != source_version:
            raise ValueError("原文件已变化，请重新核对原图")
        if not edit_id:
            return source, (source.path, source_version)
        if not re.fullmatch("[a-f0-9]{32}", edit_id):
            raise ValueError("编辑记录无效")
        folder = self.root / edit_id
        manifest = folder / "edit.json"
        if resolved_path(manifest) != manifest or not manifest.is_file():
            raise ValueError("编辑副本已过期，请恢复原图")
        record = json.loads(manifest.read_text(encoding="utf-8"))
        if (record["source"], record["version"]) != (source.path, source_version):
            raise ValueError("编辑副本与原图不匹配")
        if record["format"] not in ("png", "jpg", "webp", "bmp", "tiff", "gif"):
            raise ValueError("编辑格式无效")
        path = folder / (Path(source.path).stem + "." + record["format"])
        if resolved_path(path) != path or current_version(path) != record["output"]:
            raise ValueError("编辑副本已变化，请重新应用")
        return source, (str(path), record["output"])

    def apply(self, feature, entry_id, source_version, options, edit_id=None):
        if feature not in ("basic_process", "transparent_image", "image_overlay", "metadata_edit", "upscale"):
            raise ValueError("此工具需要批量模式")
        source, (base, stamp) = self.base(entry_id, source_version, edit_id)
        opts = self.features.normalize(feature, options)
        if feature == "basic_process" and opts["geometry"]["enable_resize"] and opts["sizes"]:
            raise ValueError("单图编辑每次只能应用一个规格")
        self.features.preflight(feature, opts)
        self.features.resources(feature, opts)
        if feature == "transparent_image":
            opts["keep_matting"] = False
        fmt, _ = image_format(self.features.format(feature, opts), Path(base))
        token = uuid4().hex
        folder = self.root / token
        target = folder / (Path(source.path).stem + "." + fmt)
        before = file_stamp(base)
        if version(before) != stamp:
            raise ValueError("编辑输入已变化")
        if resolved_path(folder) != folder:
            raise ValueError("编辑目录不可用")
        folder.mkdir(parents=True, exist_ok=False)
        item = OutputTarget(entry_id, base, 1, str(target), None, fmt, False, (), str(folder), before, None, None)
        try:
            result = self.features.process(feature, item, opts, confirm_overwrite=False, cancelled=lambda: False)
            self.base(entry_id, source_version, edit_id)
            atomic_json(folder / "edit.json", {"source": source.path, "version": source_version,
                                              "format": fmt, "output": current_version(target)})
        except Exception:
            if resolved_path(folder) == folder:
                io_path(target).unlink(missing_ok=True)
                folder.rmdir()
            raise
        return {"edit_id": token, "format": fmt, "width": result["width"],
                "height": result["height"], "warnings": result.get("warnings", [])}

    def info(self, entry_id, source_version, edit_id=None, target=None):
        source, (base, _) = self.base(entry_id, source_version, edit_id)
        path = Path(source.path)
        fmt = image_format("", Path(base))[0]
        write = not self.materials.is_temporary(entry_id) and not is_raw_path(path) and _ext(path) == fmt
        if write:
            try:
                require_writable_file(path)
                check_folder(path.parent, path.parent)
            except (OSError, ValueError):
                write = False
        return {"source": str(path), "format": fmt, "allow_overwrite": write,
                "target_version": current_version(target) if target else ""}

    def discard(self, entry_id, source_version, edit_ids):
        """只回收已被覆盖或从历史分支移除的完整副本，原件版本此时可能已改变。"""
        source, = self.materials.select([entry_id])
        removed = 0
        for token in edit_ids:
            if not re.fullmatch("[a-f0-9]{32}", token):
                continue
            folder = self.root / token
            manifest = folder / "edit.json"
            try:
                if resolved_path(manifest) != manifest:
                    continue
                record = json.loads(manifest.read_text(encoding="utf-8"))
                if (record["source"], record["version"]) != (source.path, source_version):
                    continue
                if record["format"] not in ("png", "jpg", "webp", "bmp", "tiff", "gif"):
                    continue
                path = folder / (Path(source.path).stem + "." + record["format"])
                if not record["output"] or current_version(path) != record["output"]:
                    continue
                io_path(path).unlink()
                manifest.unlink()
                folder.rmdir()
                removed += 1
            except (OSError, KeyError, TypeError, ValueError):
                continue
        return {"removed": removed}

    def save(self, entry_id, source_version, target, edit_id=None, target_version=""):
        source, (base, stamp) = self.base(entry_id, source_version, edit_id)
        info = self.info(entry_id, source_version, edit_id)
        path = Path(target)
        if absolute_path(target) != path or path.is_relative_to(self.root):
            raise ValueError("保存位置不可用")
        if _ext(path) != info["format"]:
            raise ValueError("文件扩展名与成片格式不一致，请先转换格式")
        own = path_key(path) == path_key(Path(source.path))
        if own and (not info["allow_overwrite"] or not edit_id):
            raise ValueError("此原图不能覆盖，请另存为")
        before, after = file_stamp(source.path), file_stamp(path)
        if version(before) != source_version or version(after) != target_version:
            raise ValueError("原图或目标文件已变化，请重新核对")
        item = OutputTarget(entry_id, source.path, 1, target, None, info["format"], bool(target_version),
                            (), str(path.parent), before, after, None)
        self.materials.protect_target(item)

        def publish(temp):
            if _ext(Path(base)) == info["format"]:
                copyfile(io_path(base), temp)
            else:
                with load_source(base) as image:
                    image.save(temp, "PNG")
            if current_version(base) != stamp:
                raise ValueError("编辑副本已变化，请重新应用")

        commit_file(item, publish, confirm_overwrite=bool(target_version))
        result = current_version(path)
        if own:
            self.materials.committed(target, result)
        return {"path": target, "version": result, "overwritten": own}
