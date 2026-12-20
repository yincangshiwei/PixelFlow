"""工作流图结构、端口、独立输出策略与拓扑顺序。无文件系统访问。"""
from __future__ import annotations

import math
import re
from collections import deque
from copy import deepcopy

SPECIAL = {"path":"目录路径", "folder":"读取图片目录", "source":"当前素材", "output":"输出保存",
           "rename":"高级批量重命名"}
LIMITS = (1,2,3,4,6,8)
LEGACY_OPTIONS = {"mode":"custom","sub":False,"keep":False,"replace":False,"matting":False}
DEFAULTS = {"mode":"desktop","sub":True,"keep":True,"replace":False,"matting":False,"routing":"auto"}


def _fields(value, keys, label):
    if not isinstance(value,dict) or value.keys()!=set(keys):
        raise ValueError(f"{label}字段不完整或不受支持")


def _text(value, size=16384):
    return isinstance(value,str) and len(value)<=size and "\0" not in value


def _output(raw, kind):
    keys = ["enabled","path","name"]
    if isinstance(raw,dict) and "options" in raw:
        keys.append("options")
        options = raw["options"]
        routed = isinstance(options,dict) and "routing" in options
        _fields(options, DEFAULTS if routed else LEGACY_OPTIONS,"输出设置")
        if (options["mode"] not in ("desktop","custom","copy","overwrite")
                or any(type(options[k]) is not bool for k in ("sub","keep","replace","matting"))
                or routed and options["routing"] not in ("auto","local","replace")):
            raise ValueError("输出设置选项无效")
    _fields(raw, keys, "输出")
    if (not _text(raw["name"],240) or not _text(raw["path"]) or type(raw["enabled"]) is not bool
            or raw["enabled"] and kind in SPECIAL and kind != "rename"):
        raise ValueError("独立输出配置无效")
    if kind == "rename" and not raw["enabled"]:
        raise ValueError("重命名节点需要独立输出")
    if kind == "rename" and "options" in raw:
        if options["mode"] == "overwrite" or options["replace"] or options.get("routing") == "replace":
            raise ValueError("重命名节点仅支持另存副本")


class Graph:
    def __init__(self, raw, names):
        _fields(raw,("version","name","nodes","edges"),"工作流")
        version = raw["version"]
        if type(version) is not int or version not in (1,2) or not _text(raw["name"],240) or not raw["name"].strip():
            raise ValueError("工作流版本或名称无效")
        if (not isinstance(raw["nodes"], list) or not 1<=len(raw["nodes"])<=128
                or not isinstance(raw["edges"], list) or len(raw["edges"])>256):
            raise ValueError("工作流需要 1–128 个节点，最多 256 条连线")
        self.names = {**names, **SPECIAL}
        self.flow = deepcopy(raw)
        self.flow["version"] = 2
        self.nodes = {}
        self.labels = {}
        self.parents = {}
        self.children = {}
        self.ports = {}
        for number, node in enumerate(self.flow["nodes"],1):
            required = ["id","kind","params","x","y","preset"]+([] if version==1 else ["output"])
            _fields(node,required,f"第 {number} 个节点")
            key,kind = node["id"],node["kind"]
            if (not _text(key,128) or not re.fullmatch(r"[\w-]+",key)
                    or key in self.nodes or key in ("__proto__","constructor","toString","hasOwnProperty")):
                raise ValueError(f"第 {number} 个节点编号无效或重复")
            if not isinstance(kind,str) or kind not in self.names:
                raise ValueError(f"第 {number} 个节点类型未知")
            label = f"#{number} {self.names[kind]}"
            self.labels[key] = label
            if (not _text(node["preset"],240) or any(type(v) not in (int,float) or
                    abs(v)>1e6 or not math.isfinite(v) for v in (node["x"],node["y"]))):
                raise ValueError(label+" · 坐标或预设无效")
            if version==1:
                node["output"] = {"enabled":False,"name":self.names[kind],"path":""}
            _output(node["output"],kind)
            params = node["params"]
            if not isinstance(params,dict):
                raise ValueError(label+" · 参数应为对象")
            if kind in SPECIAL and kind != "rename":
                _fields(params, {"path":["path"],"source":["selected"],"folder":[],"output":["name"]}[kind],label)
                if (kind=="source" and type(params["selected"]) is not bool
                        or kind=="path" and not _text(params["path"])
                        or kind=="output" and not _text(params["name"],240)):
                    raise ValueError(label+" · 参数无效")
            self.nodes[key] = node
            self.parents[key] = []
            self.children[key] = []
            self.ports[key] = {}
        for edge in self.flow["edges"]:
            self._edge(edge,version)
        self.order = self._ordered()
        for key in self.order:
            self._check_inputs(key)
        if not any(self.saves(key) for key in self.order):
            raise ValueError("请启用独立输出或连接输出保存节点")

    def kind(self,key):
        return self.nodes[key]["kind"]

    def saves(self,key):
        return self.kind(key)=="output" or self.nodes[key]["output"]["enabled"]

    def _edge(self,edge,version):
        _fields(edge,["from","to","input"]+([] if version==1 else ["port"]),"连线")
        if version==1:
            edge["port"]="result"
        a,b,p,slot = edge["from"],edge["to"],edge["port"],edge["input"]
        if (not all(isinstance(x,str) for x in (a,b,p,slot)) or a not in self.nodes
                or b not in self.nodes or a==b):
            raise ValueError("连线存在无效端点或自连")
        if ((p=="saved" and not self.saves(a)) or p not in ("result","saved")
                or (p=="result" and self.kind(a)=="output") or slot in self.ports[b]):
            raise ValueError(self.labels[b]+" · 来源端口无效或输入已连接")
        self.ports[b][slot]=edge
        if a not in self.parents[b]:
            self.parents[b].append(a)
            self.children[a].append(b)

    def _ordered(self):
        counts = {n:len(parents) for n,parents in self.parents.items()}
        queue = deque(k for k,v in counts.items() if v==0)
        order = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for child in self.children[current]:
                counts[child]-=1
                if not counts[child]:
                    queue.append(child)
        if len(order)!=len(counts):
            raise ValueError("工作流有环路，请检查 "+next(self.labels[n] for n,c in counts.items() if c))
        return order

    def _check_inputs(self,key):
        kind,ports,label = self.kind(key),self.ports[key],self.labels[key]
        main = {"source":"","path":"","folder":"path","output":"data"}.get(kind,"images")
        if main and main not in ports:
            raise ValueError(label+" · 缺少输入 "+main)
        if not self.saves(key) and not self.children[key]:
            raise ValueError(label+" · 分支末端未保存")
        for slot,edge in ports.items():
            a = edge["from"]
            is_path = self.kind(a)=="path" or edge["port"]=="saved"
            doc = self.kind(a)=="img2doc" or (self.kind(a)=="output" and
                    self.kind(self.ports[a]["data"]["from"])=="img2doc")
            if not slot:
                valid = False
            elif slot=="path" and self.saves(key):
                valid = is_path
            elif slot!=main:
                valid = False
            elif slot=="data":
                valid = not is_path
            elif slot=="path":
                valid = is_path and not doc
            else:
                valid = not doc
            if not valid:
                raise ValueError(label+" · 输入端口类型不匹配 "+slot)

    def data(self,key):
        ports = self.ports[key]
        return ports.get("images") or ports.get("data") or (ports.get("path") if self.kind(key)=="folder" else None)

    def route(self,key):
        """沿数据边查找最近保存节点。仅作为路径的边不参与继承。"""
        opts = self.nodes[key]["output"].get("options", LEGACY_OPTIONS)
        linked = self.ports[key].get("path")
        edge = self.data(key)
        direct = edge["from"]
        parent = direct
        while parent and not self.saves(parent):
            previous = self.data(parent)
            parent = previous["from"] if previous else None
        if parent and "path" not in self.ports[parent] and self.nodes[parent]["output"].get(
                "options",LEGACY_OPTIONS)["mode"] in ("copy","overwrite"):
            parent = None
        replace = not linked and opts.get("routing")=="replace"
        inherit = replace or (parent and opts.get("routing")=="auto" and opts["mode"]=="desktop")
        upstream = linked["from"] if linked else parent if inherit else None
        original = not upstream and opts["mode"] in ("copy","overwrite")
        if replace:
            if not parent or parent!=direct or self.kind(key)=="img2doc":
                raise ValueError("仅可覆盖直接上游保存的一一对应主文件")
            if len(self.children[parent])!=1:
                raise ValueError("上游供多个分支使用，禁止覆盖")
        sub = ""
        if opts["sub"] and not original and not replace:
            sub = self.labels[key] if opts.get("routing") else "PixelFlow_output"
        return opts, upstream, original, replace, sub
