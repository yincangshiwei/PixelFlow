"""工作流只读预检和不可变执行清单，原目录、内存主结果、已保存目录分别解析。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import OrderedDict
from dataclasses import dataclass, asdict, field
from pathlib import Path
from uuid import uuid4

from config import APP_VERSION
from core.metadata_utils import fields_for_format
from engine.domain.output import OutputSource, build_stem
from engine.domain.workflow import Graph, SPECIAL, LIMITS
from engine.adapters.materials import EXTRA, IMAGE_EXTS
from engine.adapters.output_files import absolute_path, check_folder, image_format, path_key
from engine.adapters.paths import io_path, plain_path, resolved_path
from engine.adapters.state import current_version
from engine.adapters.transparent import load_source
from engine.adapters.layers import text_warnings
from engine.features.documents import sorted_groups
from engine.features.basic import for_size, size_count, size_suffix
from engine.features.organize import normalize_rename, rename_stems
from engine.features.transparent import restore_matting_options

# 持久化清单的算法版本随不兼容的解码、处理或目录变更递增。
ENGINE_VERSION = APP_VERSION+"/workflow-1"
DOCS = {"pdf","docx","pptx"}


class SourceProbes:
    """仅缓存解码成功的尺寸，按文件版本和内容摘要复用。目录、权限和同名检查每次重做。"""
    def __init__(self, limit=4096):
        self.entries = OrderedDict()
        self.limit = limit

    def inspect(self, file, version):
        # 同尺寸、同 mtime 的外部修改也不能命中。缓存不持有图片或文件句柄。
        with io_path(file).open("rb") as stream:
            checksum = hashlib.file_digest(stream,"sha256").hexdigest()
        previous = self.entries.get(file)
        if previous and previous[:2]==(version,checksum):
            size = previous[2]
        else:
            with load_source(file) as image:
                size = image.size
        if current_version(file)!=version:
            raise ValueError(f"预检时源图片发生变化 {file}")
        self.entries[file] = (version,checksum,size)
        self.entries.move_to_end(file)
        if len(self.entries)>self.limit:
            self.entries.popitem(last=False)
        return size,checksum


def digest(value):
    raw = json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def execution_key(flow):
    return digest({"nodes":[{k:n[k] for k in ("id","kind","params","output")} for n in flow["nodes"]],
                   "edges":flow["edges"]})


def _checked_root(value):
    if not value or not isinstance(value,str):
        raise ValueError("请选择可用的本机目录")
    path = absolute_path(value.strip())
    # 根本身也须经宿主确认，不能让盘符映射或目录链接悄悄改变写入位置。
    if path!=Path(value.strip()):
        raise ValueError(f"目录被重定向，请直接选择目标位置 {path}")
    return path


def _name(value):
    name = value.strip()
    if (not name or len(name)>240 or name.endswith(".")
            or re.search(r'[\\/:*?"<>|\x00-\x1f]',name)
            or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)",name,re.I)
            or re.search(r"\.(png|jpe?g|webp|tiff?|bmp|gif|pdf|pptx?|docx?)$",name,re.I)):
        raise ValueError("请填写合法的无扩展名输出名称")
    return name


@dataclass
class Step:
    id: str
    label: str
    kind: str
    parents: list
    options: dict
    groups: list = field(default_factory=list)
    results: list = field(default_factory=list)
    targets: list = field(default_factory=list)
    saved: list = field(default_factory=list)
    source: str = ""
    directory: str = ""
    detail: str = ""
    warnings: list = field(default_factory=list)
    resources: dict = field(default_factory=dict)
    runtime: dict = field(default_factory=dict)

    def describe(self):
        outputs = [t[k] for t in self.targets for k in ("path","extra") if t[k]]
        return {"id":self.id, "label":self.label,"detail":self.detail,"directory":self.directory,
                "source":self.source,"warnings":self.warnings,"outputs":outputs}


@dataclass
class Plan:
    flow: dict
    concurrency: int
    steps: dict[str,Step] = field(default_factory=dict)
    artifacts: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    overwrites: list = field(default_factory=list)
    snapshots: list = field(default_factory=list)
    max_pixels: int = 0
    plan_id: str = field(default_factory=lambda:uuid4().hex)
    engine: str = ENGINE_VERSION

    def match_path(self, token):
        item = self.artifacts[token]
        return item.get("match", item["label"])

    def describe(self):
        steps = [step.describe() for step in self.steps.values()]
        return {"plan_id":self.plan_id,"steps":steps,"overwrites":self.overwrites,
                "concurrency":self.concurrency,"execution_key":execution_key(self.flow),
                "outputs":list(dict.fromkeys(path for s in steps for path in s["outputs"]))}

    def to_dict(self):
        return asdict(self)

    @classmethod
    def load(cls,raw):
        if raw["engine"] != ENGINE_VERSION:
            raise ValueError("工作流引擎版本已变化，请重新规划")
        return cls(**{**raw,"steps":{key:Step(**data) for key,data in raw["steps"].items()}})


class Planner:
    def __init__(self, features, materials, probes=None):
        self.features = features
        self.materials = materials
        self.protected = {}
        self.roots = {}
        self.taken = {}
        self.directories = set()
        self.versions = {}
        self.sizes = {}
        self.bounds = {}
        self.probes = probes or SourceProbes()
        self.checked_folders = set()

    def create(self, flow, entry_ids, selected_ids, desktop, concurrency):
        if type(concurrency) is not int or concurrency not in LIMITS:
            raise ValueError("并发数应为 1、2、3、4、6 或 8")
        if len(set(selected_ids)) != len(selected_ids) or not set(selected_ids)<=set(entry_ids):
            raise ValueError("勾选项必须属于当前素材")
        names = {f.id:f.name for f in self.features.catalog}
        names["img2doc"] = "排版导出"
        graph = self.graph = Graph(flow,names)
        plan = self.plan = Plan(graph.flow,concurrency)
        self.desktop = desktop
        self.current = self.materials.select(entry_ids) if entry_ids else []
        self.selected = set(selected_ids)
        for s in self.current:
            self.protected[path_key(Path(s.path))] = s.path
        # 所有原目录与图层都先冻结，避免拓扑顺序导致早期节点覆盖另一条分支的输入。
        for key in graph.order:
            try:
                self._prepare(key)
            except (OSError,ValueError,RuntimeError) as exc:
                raise ValueError(f"{graph.labels[key]} · {exc}") from exc
        for key in graph.order:
            try:
                self._plan_node(plan.steps[key])
            except (OSError,ValueError,RuntimeError) as exc:
                raise ValueError(f"{graph.labels[key]} · {exc}") from exc
        return plan

    def _prepare(self,key):
        graph = self.graph
        n = graph.nodes[key]
        params,kind = n["params"],n["kind"]
        step = Step(key,graph.labels[key],kind,graph.parents[key],params)
        self.plan.steps[key] = step
        if kind=="path":
            folder = _checked_root(params["path"])
            step.directory = step.detail = str(folder)
            uses = [graph.data(child) for child in graph.children[key]]
            if not any(edge and edge["from"]==key for edge in uses):
                return
            scan = io_path(folder, tree=True)
            if not scan.is_dir() or not os.access(scan, os.R_OK):
                raise ValueError("素材目录不存在或无权读取")
            files = []
            def fail(exc):
                raise exc
            for root,dirs,names in os.walk(scan,onerror=fail,followlinks=False):
                base = plain_path(Path(root))
                dirs[:] = sorted(d for d in dirs if resolved_path(base/d) == base/d)
                for name in sorted(names):
                    path = base/name
                    if resolved_path(path) != path or not io_path(path).is_file():
                        continue
                    files.append(path)
                    self.protected[path_key(path)] = str(path)
            self.roots[key] = sorted(files)
        elif kind == "rename":
            step.options = normalize_rename(params)
            if "{excel}" in step.options["template"]:
                path = step.options["excel_file"]
                step.resources[path] = current_version(path)
                self.protected[path_key(Path(path))] = None
        elif kind not in SPECIAL:
            options = self.features.normalize(kind,restore_matting_options(kind,params))
            if kind=="transparent_image":
                opts = n["output"].get("options",{})
                options["keep_matting"] = bool(n["output"]["enabled"] and opts.get("matting") and options["enable_matting"])
            self.features.preflight(kind,options)
            step.options = options
            step.resources = self.features.resources(kind,options)
            if self.features.runtime:
                step.runtime = self.features.runtime.snapshot(kind,options)
                step.resources.update(step.runtime.get("files",{}))
            for path in step.resources:
                self.protected[path_key(Path(path))] = None

    def _source(self, path, rel, identity, expected=""):
        file = Path(path)
        name = str(file)
        if name not in self.versions:
            version = current_version(file)
            if not version:
                raise ValueError(f"源图片不存在 {name}")
            try:
                size,checksum = self.probes.inspect(file,version)
            except Exception as exc:
                raise ValueError(f"无法解码 {file.name} · {exc}") from exc
            self.sizes[name] = size
            self.plan.max_pixels = max(self.plan.max_pixels, math.prod(size))
            self.versions[name]=(version,checksum)
        version,checksum = self.versions[name]
        if expected and expected!=version:
            raise ValueError(f"素材已变化，请刷新原图后重新规划 {name}")
        token = "src:"+identity
        fmt = image_format("",file)[0]
        self.plan.artifacts[token] = {"label":name,"ext":fmt,"rel":rel,"source":name,"suffix":file.suffix}
        self.bounds[token] = self.sizes[name]
        self.plan.sources[token] = {"path":name,"version":version,"size":list(self.bounds[token]),"sha256":checksum}
        return token

    def _inputs(self,step):
        graph,plan = self.graph,self.plan
        origin = graph.data(step.id)
        directory = plan.steps[origin["from"]]
        restrict = step.kind=="metadata_edit" and not step.options["enable_convert"]
        if origin["port"]=="saved":
            files = directory.saved
            tokens = [key for key in files if not restrict or fields_for_format(plan.artifacts[key]["ext"])]
            label = "本批已保存目录"
        elif directory.kind=="path":
            root = Path(directory.directory)
            files = self.roots[directory.id]
            tokens = []
            for path in files:
                if path.suffix.lower() not in IMAGE_EXTS|EXTRA:
                    continue
                if restrict and path.suffix.lower() not in (".jpg",".jpeg",".png",".tif",".tiff",".webp"):
                    continue
                rel = path.parent.relative_to(root).as_posix()
                token = self._source(path,"" if rel=="." else rel,digest([directory.id,str(path)])[:32])
                tokens.append(token)
            label = "原目录"
        else:
            step.source = directory.label+" · 主结果"
            tokens = directory.results
            if restrict and any(not fields_for_format(plan.artifacts[k]["ext"]) for k in tokens):
                raise ValueError("输入包含不支持元数据的格式，请开启格式转换")
            return tokens
        formats = sorted({plan.artifacts[k]["ext"].upper() for k in tokens})
        step.source = (f"{label} · {directory.directory or '多个原图目录'} · 匹配 {len(tokens)} 张"
                       f"（{' / '.join(formats)}） · 跳过 {len(files)-len(tokens)} 项")
        if not tokens:
            raise ValueError(step.source+"，没有可处理的图片")
        return tokens

    def _plan_node(self,step):
        graph,plan = self.graph,self.plan
        p,kind = step.options,step.kind
        if kind=="path":
            return
        if kind=="source":
            for source in self.current:
                if not p["selected"] or source.entry_id in self.selected:
                    rel = Path(source.relative_path).parent.as_posix() if source.relative_path else ""
                    step.results.append(self._source(source.path,"" if rel=="." else rel,source.entry_id,
                                                     source.source_version))
            step.source = "勾选素材" if p["selected"] else "全部素材"
            if not step.results:
                raise ValueError("请先添加并勾选素材" if p["selected"] else "请先添加素材")
            step.detail = f"{len(step.results)} 张图片"
            return
        tokens = self._inputs(step)
        count = size_count(p) if kind == "basic_process" else 1
        step.detail = f"{len(tokens)} 张图片"
        if kind=="output":
            step.detail = f"{len(tokens)} 个文件"
        if kind=="folder":
            step.results = tokens.copy()
            return
        if kind=="img2doc":
            sources = [OutputSource(k,plan.match_path(k)) for k in tokens]
            step.groups = [[item.entry_id for item in g] for g in sorted_groups(sources,p)]
            pages = sum(math.ceil(len(g)/p["count_per_page"]) for g in step.groups)
            step.detail += f" → {len(step.groups)} 份 {p['format']} · {pages} 页"
        else:
            if count > 1:
                if len(tokens) * count > 100000 or len(plan.artifacts) + len(tokens) * count > 200000:
                    raise ValueError("多规格输出数量过多，请减少规格或分批处理")
                step.detail += f" → {len(tokens)*count} 张图片"
            step.groups = [[token] for token in tokens for _ in range(count)]
        dlss_modes = None
        if kind=="upscale" and p["engine"]=="dlss5":
            from core.upscale.dlss5 import plan_passes
            engine = p["engines"]["dlss5"]
            dlss_modes = plan_passes(engine["target_scale"])[0] if engine["use_multi_pass"] else (engine["scale_mode"],)
        for index,group in enumerate(step.groups):
            info = plan.artifacts[group[0]].copy()
            if count > 1:
                info["multiple"] = True
            if kind=="img2doc":
                merged = len({Path(plan.artifacts[k]["label"]).parent for k in group})>1
                parent = Path(info["label"]).parent
                ext = p["format"].lower()
                name = parent.name if p["group_by_folder"] else "图片排版"
                info = {"label":str(parent/(name+"."+ext)),"ext":ext,"source":"",
                        "rel":info["rel"] if p["group_by_folder"] else "","merged":merged}
            elif kind=="rename":
                info["match"] = info.get("origin", plan.match_path(group[0]))
            elif kind!="output":
                info.pop("suffix", None)
                info["ext"] = self.features.format(kind,p) or info["ext"]
            if kind in ("img2doc","image_overlay"):
                for warning in text_warnings(p,(plan.match_path(k) for k in group)):
                    if warning not in step.warnings:
                        step.warnings.append(warning)
            token = f"{step.id}:r:{index}"
            step.results.append(token)
            plan.artifacts[token]=info
            # 用上游输出尺寸估计在途像素。裁边前无法得知实际尺寸，按未裁边的上界估算。
            w,h = self.bounds[group[0]]
            if kind=="transparent_image" and p["enable_layout"]:
                w,h = p["canvas_w"],p["canvas_h"]
            elif kind=="basic_process":
                g = for_size(p, index % count)["geometry"]
                if g["enable_rotate"] and g["rotate"] in (90, 270):
                    w, h = h, w
                if g["enable_resize"] and not g["no_upscale"]:
                    # 执行前未解码裁框，短边和单边约束按允许的像素上限保守估算。
                    if g["resize_mode"] == "fit":
                        w, h = g["resize_w"], g["resize_h"]
                    elif g["resize_mode"] == "long":
                        w = h = g["resize_w"]
                    else:
                        from PIL import Image
                        plan.max_pixels = max(plan.max_pixels, Image.MAX_IMAGE_PIXELS or 89478485)
            elif kind=="upscale":
                if dlss_modes:
                    from core.upscale.dlss5 import apply_output_cap,MAX_OUTPUT_LONG,MAX_OUTPUT_SHORT
                    _,w,h,truncated = apply_output_cap(w,h,dlss_modes)
                    if truncated:
                        w,h = MAX_OUTPUT_LONG,MAX_OUTPUT_SHORT
                else:
                    factor = int(p["engines"]["imagesr"]["factor"])
                    w,h = w*factor,h*factor
            elif kind=="img2doc":
                from engine.adapters.pages import page_size
                w,h = page_size(p)
            self.bounds[token] = (w,h)
            plan.max_pixels = max(plan.max_pixels,w*h)
        if graph.saves(step.id):
            self._destinations(step)

    def _destinations(self,step):
        graph,plan = self.graph,self.plan
        node = graph.nodes[step.id]
        opts,via,original,replace,sub = graph.route(step.id)
        rewrite = original and opts["mode"]=="overwrite"
        count = size_count(step.options) if step.kind == "basic_process" else 1
        if rewrite and any(plan.artifacts[k].get("multiple") for k in step.results):
            raise ValueError("多规格输出不能覆盖原图，请选择另存位置")
        overwrite = bool(rewrite or replace or (not original and opts["replace"]))
        stems = None
        if step.kind == "rename":
            if overwrite:
                raise ValueError("重命名节点仅支持另存副本")
            stems = rename_stems([plan.match_path(k) for k in step.results], step.options)
        linked = plan.steps.get(via)
        rename = step.kind=="basic_process" and step.options["enable_rename"] and not (rewrite or replace)
        base = "" if rewrite or replace or rename or stems else _name(
            step.options["name"] if step.kind=="output" else node["output"]["name"])
        if replace and (len(step.results)!=len(linked.saved) or any(
                plan.artifacts[a]["ext"]!=plan.artifacts[b]["ext"] or plan.artifacts[a]["ext"] in DOCS
                for a,b in zip(step.results,linked.saved))):
            raise ValueError("覆盖上游需要同格式且一一对应的图片")
        if not original:
            if linked and not linked.directory:
                raise ValueError("上游无公共输出目录")
            root = _checked_root(linked.directory if linked else node["output"]["path"]
                                 if opts["mode"]=="custom" else self.desktop)
            public = root/sub if sub else root
            step.directory = str(public)
        else:
            parents = {Path(plan.artifacts[k]["label"]).parent for k in step.results}
            step.directory = str(next(iter(parents))) if len(parents)==1 else ""
        if overwrite:
            step.detail += " · "+("覆盖上游文件" if replace else "覆盖原图，RAW 另存" if rewrite else "覆盖同名")
        for index,token in enumerate(step.results):
            info = plan.artifacts[token]
            label = Path(info["label"])
            ext = info["ext"]
            rel = info["rel"] if original or opts["keep"] else ""
            if original:
                if info.get("merged"):
                    raise ValueError("跨目录合并请指定公共输出目录或按目录分组")
                root = folder = label.parent
            else:
                folder = public/rel if rel else public
            if replace:
                prior = plan.artifacts[linked.saved[index]]
                candidate = Path(prior["label"])
                # RAW、AVIF 等源图的可写格式会回退为 PNG，不能据此向原扩展名写入 PNG。
                suffix = candidate.suffix[1:].lower()
                if {"jpeg":"jpg","tif":"tiff"}.get(suffix,suffix) != ext:
                    raise ValueError("覆盖上游需要同格式且一一对应的图片")
                rel = prior["rel"]
            elif rewrite:
                suffix = label.suffix[1:].lower()
                candidate = label if {"jpeg":"jpg","tif":"tiff"}.get(suffix,suffix)==ext else label.with_suffix("."+ext)
            elif stems:
                # 源文件只复制，保留 .JPEG、相机 RAW 等实际扩展名。上游转码后沿用新格式。
                suffix = info.get("suffix", "."+ext)
                candidate = folder/(stems[index]+suffix)
                info["suffix"] = suffix
            elif rename:
                stem = _name(build_stem(label.stem,step.options,index//count+1)) + size_suffix(step.options,index%count)
                candidate = folder/(stem+"."+ext)
            else:
                stem = base+(f"_{index//count+1:03d}" if len(step.results)>count else "")
                if count > 1:
                    stem += size_suffix(step.options,index%count)
                candidate = folder/(stem+"."+ext)
            owner = info.get("source") if rewrite else None
            target = self._reserve(step,candidate,root,overwrite,owner,via if replace else None)
            if step.options.get("keep_matting"):
                extra = self._reserve(step,Path(target["path"]).with_suffix("").with_name(
                    Path(target["path"]).stem+"_matted.png"),root,overwrite,None,None)
                target.update(extra=extra["path"],extra_version=extra["version"])
            step.targets.append(target)
            saved = f"{step.id}:s:{index}"
            step.saved.append(saved)
            plan.artifacts[saved] = {"label":target["path"],"ext":ext,"rel":rel,"source":""}
            if ext not in DOCS:
                plan.artifacts[saved].update(origin=info.get("origin",info["label"]),
                                             suffix=Path(target["path"]).suffix)
            if "match" in info:
                plan.artifacts[saved]["match"] = info["match"]
            if step.kind == "rename":
                # 两个端口均基于新副本。匹配字段单独传递，不能参与输出位置判断。
                info.update(plan.artifacts[saved])
            self.bounds[saved] = self.bounds[token]

    def _reserve(self,step,path,root,overwrite,owner,prior):
        if (path.parent,root) not in self.checked_folders:
            check_folder(path.parent,root)
            self.checked_folders.add((path.parent,root))
        version = current_version(path)
        candidate = path
        number = 0
        while True:
            key = path_key(candidate)
            if (self.taken.get(key)!=prior or key in self.directories or
                    any(path_key(d) in self.taken for d in path.parents) or
                    key in self.protected and (not owner or owner!=self.protected[key])):
                raise ValueError(f"目标与其他输入、输出或目录冲突 · {candidate}")
            if overwrite or not version:
                break
            number += 1
            candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")
            version = current_version(candidate)
        self.taken[key] = step.id
        self.directories.update(path_key(p) for p in candidate.parents)
        if owner and owner==self.protected.get(key):
            self.plan.snapshots.append(owner)
        if overwrite:
            self.plan.overwrites.append(str(candidate))
        return {"path":str(candidate),"root":str(root),"version":version,"replace_from":prior,
                "overwrite":overwrite,"extra":"","extra_version":""}
