"""只读检索已写入的逐轮日志。分页位置由轮次 ID 和该行的起始字节构成。"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import stat
from core.diagnostics import safe_text, describe_error

IDENTITY = re.compile("[a-f0-9]{32}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
MAINTENANCE = {
    "detect":"检测本机配置", "check_env":"验证模型环境", "verify":"校验运行时", "diagnose":"生成诊断报告",
    "install_uv":"安装或修复 uv", "repair":"创建或修复环境", "rebuild":"重建隔离环境", "download":"下载权重",
    "install_dlss":"安装 DLSS 5", "install_imagesr":"安装 ImageSR 依赖",
    "download_imagesr":"下载 ImageSR 模型", "verify_imagesr":"校验 ImageSR 环境与模型",
}
NAMES = {
    "started":"开始执行", "processing":"处理中", "running":"节点开始", "processed":"处理完成",
    "committing":"正在提交", "committed":"已写出", "succeeded":"已完成", "failed":"处理失败",
    "interrupted":"已中断", "blocked":"下游阻塞", "cancelled":"已取消", "reused":"沿用已有结果",
    "finished":"本轮结束",
}
MAX_SCAN = 8*1024*1024
MAX_LINE = 4*1024*1024


def _record(batch, data):
    if DAY.fullmatch(batch):
        if not IDENTITY.fullmatch(data["id"]):
            raise ValueError("维护记录编号无效")
        status, action = data["status"], data["action"]
        level = "error" if status=="failed" or data["stage"]=="error" else (
            "warn" if status=="cancelled" else "ok" if status=="completed" else "info")
        title = MAINTENANCE.get(action, "环境维护")
        if action in ("repair","rebuild","download","check_env"):
            title += " · " + str(data["model"]).upper()
        return {"id":f'{batch}:{data["id"]}:{data["seq"]}',"batch":batch,"seq":data["seq"],
                "job":f'配置-{data["id"][:8]} · {title}',"level":level,"time":data["time"],
                "text":describe_error(data["message"]) if level=="error" else safe_text(data["message"]),
                "node":None,"item":None,"detail":safe_text(json.dumps(data,ensure_ascii=False),None)}
    if (data.get("run_id") or data.get("job_id")) != batch:
        raise ValueError("批次号与日志文件不符")
    e = data["payload"]
    t = data["type"]
    label = (str(e["node_label"])+" · " if e.get("node_label") else "")+NAMES[t]
    source = e.get("path") or e.get("target") or e.get("source")
    hint = e.get("log_error") or e.get("reason") or e.get("message") or e.get("detail") or e.get("name") or source
    if e.get("warnings"):
        hint = "；".join(str(v) for v in (hint,*e["warnings"]) if v)
    hint = hint or e.get("status")
    if hint:
        label += " · " + (describe_error(hint) if t=="failed" or e.get("log_error") else str(hint))
    if "run_id" in data:
        job = f'流程 {batch[:8]} · 第 {data["attempt"]} 轮'
    else:
        job = f'批次 {data["session_id"][:8]} / {batch[:8]}'
    level = "info"
    if t=="failed" or e.get("log_error") or e.get("status")=="failed":
        level = "error"
    elif t in ("cancelled","interrupted","blocked") or e.get("warnings") or e.get("status")=="cancelled":
        level = "warn"
    elif t in ("succeeded","committed","finished","reused"):
        level = "ok"
    return {"id":f'{batch}:{data["seq"]}',"batch":batch,"seq":data["seq"],"job":job,
            "level":level, "time":data["time"], "text":safe_text(label),
            "item":data.get("entry_id"), "node":data.get("node_id"),
            "detail":safe_text(json.dumps(data,ensure_ascii=False,separators=(", ",": ")),None)}


class History:
    def __init__(self, data_dir, features):
        self.data = Path(data_dir).resolve()
        self.features = set(features)

    def _entries(self, area):
        if area=="runtime":
            root = self.data/"logs/runtime"
        elif area=="workflow":
            root = self.data/"workflows/runs"
        elif area in self.features:
            root = self.data/"logs"/area/"jobs"
        else:
            raise ValueError("无法识别的日志分区")
        if root.resolve()!=root:
            raise ValueError("日志目录不可重定向")
        files = []
        # glob 会把部分系统上的权限拒绝当成“无匹配记录”。仅首次使用允许目录不存在。
        try:
            children = list(root.iterdir())
        except FileNotFoundError:
            return []
        for child in children:
            if area=="workflow":
                key, path = child.name, child/"events.jsonl"
                if child.is_symlink() or not child.is_dir() or child.resolve()!=child:
                    continue
            else:
                if child.suffix != (".log" if area=="runtime" else ".jsonl"):
                    continue
                key, path = child.stem, child
            if not (DAY if area=="runtime" else IDENTITY).fullmatch(key) or path.is_symlink() or path.parent.is_symlink():
                continue
            try:
                info = path.stat()
                if stat.S_ISREG(info.st_mode):
                    files.append((info.st_mtime_ns,key,path))
            except FileNotFoundError:
                continue
        return sorted(files,reverse=True)

    def list(self, area, offset=0):
        entries = self._entries(area)
        batches = []
        for mtime,batch,file in entries[offset:offset+100]:
            label = batch[:8]
            stamp = datetime.fromtimestamp(mtime/1e9,tz=timezone.utc).isoformat()
            try:
                if file.resolve()!=file:
                    raise ValueError("日志文件位置已改变")
                with file.open("rb") as stream:
                    data = json.loads(stream.readline(MAX_LINE+1))
                row = _record(batch,data)
                label = row["job"]
                if area=="runtime":
                    label = "环境维护 · "+batch
                elif area=="workflow":
                    label = "流程 "+batch[:8]+" · "+safe_text(data["payload"].get("name") or "工作流",72)
                stamp = row["time"]
            except (OSError,ValueError,TypeError,AttributeError,KeyError) as exc:
                label += " · 首行不可用 · "+safe_text(describe_error(exc),300)
            batches.append({"id":batch,"time":stamp,"label":label})
        return {"batches":batches,"more":offset+100<len(entries)}

    def query(self, area, batch=None, cursor=None, level=None, term=None, node=None, limit=100):
        if not 1<=limit<=150:
            raise ValueError("每页 1 至 150 条")
        identity = DAY if area=="runtime" else IDENTITY
        if batch and not identity.fullmatch(batch):
            raise ValueError("批次号无效")
        entries = [r for r in self._entries(area) if not batch or r[1]==batch]
        pos = offset = 0
        if cursor:
            if not re.fullmatch(identity.pattern+r":\d{1,15}",cursor):
                raise ValueError("无效的日志页码")
            token,value = cursor.split(":")
            offset = int(value)
            pos = next((i for i,r in enumerate(entries) if r[1]==token),-1)
            if pos<0:
                raise ValueError("日志文件已移除，请刷新批次")
        term = (term or "").casefold()
        size = scanned = 0
        rows = []
        for i,(_,key,path) in enumerate(entries[pos:]):
            if i>=30 or scanned>=MAX_SCAN:
                return {"rows":rows,"cursor":f"{key}:0"}
            if path.resolve()!=path:
                raise ValueError("日志文件位置已改变")
            with path.open("rb") as stream:
                if not i and offset:
                    stream.seek(offset-1)
                    if stream.read(1)!=b"\n":
                        raise ValueError("日志页码不在行边界")
                while True:
                    start = stream.tell()
                    line = stream.readline(MAX_LINE+1)
                    if len(line)>MAX_LINE:
                        raise ValueError("日志行过长，请核对原始记录")
                    if not line.endswith(b"\n"):
                        break
                    if len(rows)>=limit or scanned>=MAX_SCAN:
                        return {"rows":rows,"cursor":f"{key}:{start}"}
                    scanned += len(line)
                    try:
                        row = _record(key,json.loads(line))
                    except (ValueError,AttributeError,KeyError,TypeError):
                        row = {"id":f"{key}:bad-{start}","batch":key,"time":"","level":"error","seq":0,
                               "job":key[:8],"text":"无法解析日志记录","detail":f"字节位置 {start}",
                               "node":None,"item":None}
                    if level and row["level"]!=level or node and row["node"]!=node:
                        continue
                    if term and term not in (row["text"]+row["job"]+row["detail"]).casefold():
                        continue
                    n = len(json.dumps(row,ensure_ascii=False).encode("utf-8"))
                    if n>3_600_000:
                        raise ValueError("单项日志超出协议上限，请从日志目录查看原始文件")
                    if rows and size+n>2_200_000:
                        return {"rows":rows,"cursor":f"{key}:{start}"}
                    rows.append(row)
                    size+=n
        return {"rows":rows,"cursor":None}
