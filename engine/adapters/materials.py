"""由宿主提供已授权的本机路径，条目身份和相对目录由原集合管理。"""
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from core.diagnostics import describe_error, safe_text
from uuid import uuid4

from PIL import Image

from services.common.file_list.collection import ImportCollection, compute_display_name
from services.common.importing import FileImportService, IMAGE_EXTS
from services.common.importing.constants import EXTRACT_EXTS
from services.contracts.import_entry import ImportSource as Source

from engine.domain.output import OutputSource, OutputTarget
from .extraction import Extractor, _read_bytes
from .output_files import path_key
from .paths import io_path, plain_path, resolved_path
from .state import current_version

EXTRA = {".avif",".heic",".heif",".jfif",".ico",".svg"}


class Materials:
    def __init__(self, data, *, cleanup=True):
        self._items = ImportCollection()
        self._snapshot = (uuid4().hex, ())
        self._by_path: dict[str, str] = {}
        self._versions: dict[str, str] = {}
        self._roots: dict[str, Path] = {}
        self._lock = Lock()
        self.extractor = Extractor(data)
        if cleanup:
            self._cleanup(data)

    def _cleanup(self, data):
        if not (self.extractor.cache.exists() or self.extractor.clipboard.exists()):
            return
        keep = set()

        def collect(_, value):
            if isinstance(value,str):
                keep.add(value)
            return value

        def collect_values(record):
            keep.update(record.keys())
            for v in record.values():
                if isinstance(v,list):
                    keep.update(item for item in v if isinstance(item,str))
                collect(None,v)
            return record
        try:
            for location in ("sessions","presets","workflows"):
                for state in (data/location).rglob("*.json"):
                    json.loads(state.read_text(encoding="utf-8"),object_hook=collect_values)
            self.extractor.cleanup(keep)
        except (OSError,ValueError,RecursionError):
            return  # 状态无法读取时保守地保留缓存

    def add(self, paths: list[str], check_size, source="file") -> dict:
        roots = [Path(p) for p in paths]
        if not all(p.is_absolute() for p in roots):
            raise ValueError("只能导入本机绝对路径")
        self.extractor.begin()
        skipped = []
        added = []
        seen = set()
        documents = []

        def skip(path,reason):
            location = plain_path(path) if isinstance(path, Path) else path
            skipped.append({"path": str(location), "reason": safe_text(describe_error(reason), 2048)})

        for path in roots:
            try:
                root = resolved_path(plain_path(path), strict=True)
                base = str(root) if io_path(root).is_dir() else None
                scan = io_path(root, tree=bool(base))
                plan = FileImportService().plan_local_import([scan])
                extras = (sorted(p for p in scan.rglob("*") if p.is_file() and p.suffix.lower() in EXTRA)
                          if base else [root] if root.suffix.lower() in EXTRA else [])
                candidates = [Path(p) for files,_ in plan.groups for p in files]+extras
                candidates += [Path(p) for p in plan.container_paths]
                if not candidates:
                    skip(path,"空目录或未找到可用素材" if base else "格式不支持")
                for raw in candidates:
                    try:
                        file = resolved_path(raw, strict=True)
                        if base and not file.is_relative_to(root):
                            skip(raw,"链接目标在所选目录外")
                            continue
                        if file.suffix.lower() in EXTRACT_EXTS:
                            if file not in seen:
                                documents.append(file)
                                seen.add(file)
                            continue
                        if file.suffix.lower() not in IMAGE_EXTS:
                            with Image.open(io_path(file)) as image:
                                image.load()
                        if file.parent == self.extractor.clipboard:
                            path_info = self.extractor.save(_read_bytes(file),"剪贴板截图",Source.PASTE_BITMAP)
                            added.append((*path_info,None))
                        else:
                            kind = Source.LOCAL_FOLDER if base else Source.LOCAL_FILE
                            kind = {"paste":Source.PASTE_PATH,"drop":Source.DRAG_DROP}.get(source,kind)
                            added.append((file,kind,"","",base))
                    except Exception as exc:
                        skip(raw,"无法解码或访问图片 · "+str(exc))
            except (OSError,ValueError,RuntimeError) as exc:
                skip(path,"路径不可用 · "+str(exc))
        for doc in documents:
            prior = len(added)+len(skipped)+len(self.extractor.pending)
            try:
                added.extend((*entry,None) for entry in self.extractor.extract(doc,skip))
            except Exception as exc:
                skip(doc,"无法提取文档图片 · "+str(exc))
            if len(added)+len(skipped)+len(self.extractor.pending)==prior:
                skip(doc,"文档中未找到可用的内嵌图片")
        return self._insert(added,skipped,check_size,self.extractor.refs())

    def references(self, ids, check_size):
        skipped = []
        def skip(path,reason):
            skipped.append({"path":str(path),"reason":safe_text(describe_error(reason), 2048)})
        added = [(*item,None) for item in self.extractor.resolve(ids,skip)]
        return self._insert(added,skipped,check_size,[])

    def _insert(self, added, skipped, check_size, references):
        entries = []
        seen = set(self._by_path)
        contents = {e.content_hash for e in self._items if e.content_hash}
        inserted = []
        try:
            for path,kind,origin,digest,base in added:
                name = str(path)
                key = path_key(path)
                if key in seen or digest and digest in contents:
                    skipped.append({"path":origin or name,"reason":"内容重复" if digest else "已导入"})
                    continue
                try:
                    version = current_version(name)
                    if not version:
                        raise ValueError("文件不可用")
                except (ValueError,OSError) as exc:
                    skipped.append({"path":origin or name,"reason":describe_error(exc)})
                    continue
                seen.add(key)
                if digest:
                    contents.add(digest)
                entry = self._items.add(name,source=kind,content_hash=digest,
                                        relative_path=path.relative_to(base).as_posix() if base else None,
                                        display_name=compute_display_name(name,base))
                inserted.append(name)
                entries.append({**asdict(entry),"source":kind.value,"source_version":version,
                                "origin":origin,"display_name":self._items.display_name_of(name)})
            snapshot = self._new_snapshot() if entries else self._snapshot
            result = {"entries":entries,"skipped":skipped,
                      "collection":{"id":snapshot[0],"count":len(snapshot[1])}}
            if references:
                result["references"] = references
            response = check_size(result)
            with self._lock:
                for row in entries:
                    self._by_path[path_key(Path(row["path"]))] = row["entry_id"]
                    self._versions[row["entry_id"]] = row["source_version"]
                    if rel := row["relative_path"]:
                        self._roots[row["entry_id"]] = Path(row["path"]).parents[len(Path(rel).parts) - 1]
                self._snapshot = snapshot
            return response if response is not None else result
        except Exception:
            self._items.remove_paths(inserted)
            raise

    def _new_snapshot(self):
        return uuid4().hex, tuple(e.entry_id for e in self._items)

    @property
    def collection_id(self):
        return self._snapshot[0]

    def protect_target(self, target: OutputTarget):
        """清单和续跑都须保护当前工作区里的其它源图，包括未勾选项。"""
        for path in (target.path, target.extra):
            if not path:
                continue
            key = path_key(Path(path))
            if key in self._by_path and key != path_key(Path(target.source)):
                raise ValueError(f"目标冲突，不能覆盖工作区中的其他原图，请更改输出位置或文件名 {path}")

    def is_temporary(self, entry_id: str) -> bool:
        entry = self._items.entry_by_id(entry_id)
        return not entry or entry.source not in (Source.LOCAL_FILE, Source.LOCAL_FOLDER,
                                                  Source.DRAG_DROP, Source.PASTE_PATH)

    def committed(self, path: str, version: str):
        # 只认执行器报告的提交版本。重新读取磁盘可能误接纳提交后的外部改动。
        if path and version:
            with self._lock:
                if entry_id := self._by_path.get(path_key(Path(path))):
                    self._versions[entry_id] = version

    def all_ids(self, snapshot_id: str) -> tuple[str, ...]:
        # 预览可能与导入并发。只展开界面实际看到的那一版集合，避免把新素材静默纳入旧计划。
        version, ids = self._snapshot
        if version != snapshot_id or not ids:
            raise ValueError("素材列表已变化或为空，请重新核对")
        return ids

    def contains_path(self, path: Path) -> bool:
        return path_key(path) in self._by_path

    def contains_entry(self, entry_id: str) -> bool:
        return self._items.entry_by_id(entry_id) is not None

    def relocate(self, source: OutputSource, destination: Path, version: str) -> dict:
        """仅供文件管理器在成功改名或移动后使用。目录内移动仍保留导入层级。"""
        old = Path(source.path)
        relative = None
        root = self._roots.get(source.entry_id)
        if root and destination.is_relative_to(root):
            relative = destination.relative_to(root).as_posix()
        with self._lock:
            self._items.relocate(source.entry_id, str(destination), relative)
            self._by_path.pop(path_key(old))
            self._by_path[path_key(destination)] = source.entry_id
            self._versions[source.entry_id] = version
            self._snapshot = uuid4().hex, self._snapshot[1]
            return {"path": str(destination), "source_version": version, "relative_path": relative,
                    "collection": {"id": self._snapshot[0], "count": len(self._snapshot[1])}}

    def select(self, ids: Sequence[str], *, snapshot_only=False) -> list[OutputSource]:
        if ids is not self._snapshot[1] and len(set(ids)) != len(ids):
            raise ValueError("素材清单中有重复条目")
        sources = []
        for order, key in enumerate(ids, 1):
            with self._lock:
                entry = self._items.entry_by_id(key)
                version = self._versions.get(key)
            # 清点工具逐行检查文件版本和可读性，丢失的一项也要出现在报告里。
            if (entry is None or not version or not snapshot_only and (
                    not io_path(entry.path).is_file() or resolved_path(Path(entry.path)) != Path(entry.path))):
                raise ValueError(f"素材不存在或已移除，请重新导入 ({key})")
            sources.append(OutputSource(key, entry.path, entry.relative_path, order, version))
        return sources

    def remove(self, entry_ids: list[str]) -> dict:
        entries = [self._items.entry_by_id(key) for key in entry_ids]
        if None in entries:
            raise ValueError("素材已移除")
        with self._lock:
            self._items.remove_paths([entry.path for entry in entries])
            for entry in entries:
                self._versions.pop(entry.entry_id, None)
                self._roots.pop(entry.entry_id, None)
                self._by_path.pop(path_key(Path(entry.path)), None)
            self._snapshot = self._new_snapshot()
        return {"collection":{"id":self._snapshot[0],"count":len(self._items)}}

    def refresh(self, entry_ids: list[str], check_size=None) -> dict:
        sources = self.select(entry_ids)
        versions = {s.entry_id: current_version(s.path) for s in sources}
        if not all(versions.values()):
            raise ValueError("原图已移动或删除，请重新导入")
        result = {"versions": versions}
        if check_size:
            check_size(result)
        with self._lock:
            if any(self._versions[s.entry_id] != s.source_version for s in sources):
                raise ValueError("刷新期间原图已变化，请重新核对")
            self._versions.update(versions)
        return result

    def clear(self) -> dict:
        with self._lock:
            self._items.clear()
            self._by_path.clear()
            self._versions.clear()
            self._roots.clear()
            self._snapshot = self._new_snapshot()
        return {}
