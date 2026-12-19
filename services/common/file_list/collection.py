"""管理素材去重、相对路径和显示顺序，按处理范围生成快照。"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Iterator

from services.contracts.import_entry import ImportEntry, ImportSource

STATUS_PENDING = "pending"


def compute_display_name(path: str, base_dir: str | None) -> str:
    """生成素材列表显示名。

    目录导入时显示相对路径，统一用 "/" 分隔。无法确定相对路径时只显示文件名。
    单独添加文件时保留一级父目录，便于区分同名文件。
    """
    if base_dir:
        try:
            return str(Path(path).relative_to(base_dir)).replace("\\", "/")
        except ValueError:
            return Path(path).name
    return f"{Path(path).parent.name}/{Path(path).name}"


@dataclass
class EntryState:
    """集合内单个条目的可变状态（条目本体不可变，状态围绕它维护）。"""

    entry: ImportEntry
    display_name: str
    job_status: str = STATUS_PENDING
    job_error: str = ""


class ImportCollection:
    """导入条目集合：增删、去重、排序同步、按范围生成输入快照。

    只依赖标准库和素材数据结构。
    """

    def __init__(self):
        self._order: list[str] = []                    # entry_id 顺序
        self._by_id: dict[str, EntryState] = {}
        self._path_to_id: dict[str, str] = {}          # 去重键：绝对路径

    # ─── 基本容器接口 ───
    def __len__(self) -> int:
        return len(self._order)

    def __iter__(self) -> Iterator[ImportEntry]:
        for eid in self._order:
            yield self._by_id[eid].entry

    def __contains__(self, path: object) -> bool:
        return isinstance(path, str) and path in self._path_to_id

    @property
    def entries(self) -> list[ImportEntry]:
        return [self._by_id[eid].entry for eid in self._order]

    def paths(self) -> list[str]:
        return [self._by_id[eid].entry.path for eid in self._order]

    # ─── 查询 ───
    def has_path(self, path: str) -> bool:
        return path in self._path_to_id

    def has_id(self, entry_id: str) -> bool:
        return entry_id in self._by_id

    def entry_by_path(self, path: str) -> ImportEntry | None:
        eid = self._path_to_id.get(path)
        return self._by_id[eid].entry if eid is not None else None

    def entry_by_id(self, entry_id: str) -> ImportEntry | None:
        st = self._by_id.get(entry_id)
        return st.entry if st is not None else None

    def state_by_path(self, path: str) -> EntryState | None:
        eid = self._path_to_id.get(path)
        return self._by_id.get(eid) if eid is not None else None

    def state_by_id(self, entry_id: str) -> EntryState | None:
        return self._by_id.get(entry_id)

    def display_name_of(self, path: str) -> str:
        st = self.state_by_path(path)
        return st.display_name if st is not None else Path(path).name

    # ─── 增加 ───
    def add(
        self,
        path: str,
        *,
        relative_path: str | None = None,
        source: ImportSource = ImportSource.LOCAL_FILE,
        content_hash: str = "",
        display_name: str | None = None,
    ) -> ImportEntry | None:
        """添加单个条目；路径已存在时返回 None（去重语义与旧列表一致）。"""
        if not path or path in self._path_to_id:
            return None
        entry = ImportEntry(
            path=path,
            relative_path=relative_path,
            source=source,
            content_hash=content_hash,
        )
        self._by_id[entry.entry_id] = EntryState(
            entry=entry,
            display_name=display_name or Path(path).name,
        )
        self._path_to_id[path] = entry.entry_id
        self._order.append(entry.entry_id)
        return entry

    def add_files(
        self,
        files: Iterable[str],
        base_dir: str | None = None,
        source: ImportSource = ImportSource.LOCAL_FILE,
    ) -> list[ImportEntry]:
        """批量添加（与旧 _insert_files 相同的路径去重与显示名规则）。

        base_dir 存在时记录相对路径（供「保留目录结构」输出使用）。
        返回实际新增的条目（重复路径被跳过）。
        """
        added: list[ImportEntry] = []
        for f in files:
            if not f or f in self._path_to_id:
                continue
            rel_path = None
            if base_dir:
                try:
                    rel_path = str(Path(f).relative_to(base_dir)).replace("\\", "/")
                except ValueError:
                    rel_path = None
            entry = self.add(
                f,
                relative_path=rel_path,
                source=source,
                display_name=compute_display_name(f, base_dir),
            )
            if entry is not None:
                added.append(entry)
        return added

    def relocate(self, entry_id: str, path: str, relative: str | None) -> ImportEntry:
        """磁盘变更成功后更新索引，保留顺序、任务状态和条目标识。"""
        state = self._by_id[entry_id]
        if self._path_to_id.get(path, entry_id) != entry_id:
            raise ValueError("目标已在素材列表中")
        old = state.entry
        state.entry = replace(old, path=path, relative_path=relative)
        state.display_name = relative or compute_display_name(path, None)
        del self._path_to_id[old.path]
        self._path_to_id[path] = entry_id
        return state.entry

    # ─── 删除 ───
    def remove_paths(self, paths: Iterable[str]) -> list[str]:
        """按路径移除条目，返回实际移除的路径列表。"""
        removed: list[str] = []
        for p in paths:
            eid = self._path_to_id.pop(p, None)
            if eid is None:
                continue
            self._by_id.pop(eid, None)
            try:
                self._order.remove(eid)
            except ValueError:
                pass
            removed.append(p)
        return removed

    def clear(self):
        self._order.clear()
        self._by_id.clear()
        self._path_to_id.clear()

    # ─── 顺序 ───
    def reorder(self, entry_ids: Iterable[str]):
        """按给定 entry_id 顺序重排集合（投影层 sortItems 后回写）。

        未知 id 忽略；缺失 id 保持原相对顺序追加在末尾（防御性兜底）。
        """
        ids = [eid for eid in entry_ids if eid in self._by_id]
        known = set(ids)
        tail = [eid for eid in self._order if eid not in known]
        self._order = ids + tail

    # ─── 输入快照（处理范围）───
    def snapshot(self, paths: Iterable[str] | None = None) -> list[tuple[str, str | None]]:
        """生成输入快照 [(完整路径, 相对路径|None), ...]，保持集合顺序。

        paths 为 None 时取全部；否则取子集（用于「仅选中」范围）。
        """
        if paths is None:
            return [
                (st.entry.path, st.entry.relative_path)
                for st in (self._by_id[eid] for eid in self._order)
            ]
        wanted = set(paths)
        return [
            (st.entry.path, st.entry.relative_path)
            for st in (self._by_id[eid] for eid in self._order)
            if st.entry.path in wanted
        ]

    # ─── 任务状态（批处理投影）───
    def set_job_status(self, path: str, status: str, error: str = "") -> bool:
        st = self.state_by_path(path)
        if st is None:
            return False
        st.job_status = status
        st.job_error = error or ""
        return True

    def reset_job_status(self):
        for eid in self._order:
            st = self._by_id[eid]
            st.job_status = STATUS_PENDING
            st.job_error = ""

    def job_status(self, path: str) -> str:
        st = self.state_by_path(path)
        return st.job_status if st is not None else STATUS_PENDING
