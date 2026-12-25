"""在引擎私有目录保留无损像素和编码文件。只有提交记录中的主文件可以作为 saved 输入。"""
from __future__ import annotations

import hashlib
import json
import logging
from contextlib import nullcontext
from pathlib import Path

from core.image_io import is_raw_path
from core.matting.trace import matting_context
from core.metadata_utils import detect_true_format, normalize_format_name
from core.processors.transparent_processor import TransparentImageProcessor
from engine.adapters.documents import save_document
from engine.adapters.image_budget import image_cost
from engine.adapters.image_outputs import save_metadata,save_processed,encode_image
from engine.adapters.output_commit import commit_file
from engine.adapters.source_files import copy_verified
from engine.adapters.output_files import check_folder,file_stamp
from engine.adapters.paths import io_path
from engine.adapters.state import atomic_json,current_version,version
from engine.adapters.transparent import load_source,write_result,save_image,prepare_matting_device
from engine.application.image_schedule import MattingPipeline,run_ordered
from engine.domain.output import OutputTarget,DocumentInput
from engine.features.registry import check_resources
from engine.features.basic import for_size, size_count


def artifact(pixel, encoded=None, extra=None, result=None):
    files = [str(p) for p in (pixel,encoded,extra) if p]
    return {"pixel":str(pixel),"encoded":str(encoded or pixel),"extra":str(extra or ""),
            "versions":{p:current_version(p) for p in set(files)},
            "result":{k:v for k,v in (result or {}).items() if k in (
                "format","width","height","pages","warnings","details")}}


def _read(record, mode="pixel"):
    path = record[mode]
    if not path or not record["versions"].get(path) or current_version(path)!=record["versions"][path]:
        raise ValueError(f"输入或中间文件已变化 {path}")
    return path


def _stream(source,cancelled,*,dest=None,checksum=None):
    # 冻结时边复制边计算摘要，重试时只读校验。大文件也能在块间响应取消。
    with io_path(source).open("rb") as src:
        for block in iter(lambda:src.read(1024*1024),b""):
            if cancelled():
                raise InterruptedError("已停止读取")
            if dest is not None:
                dest.write(block)
            if checksum is not None:
                checksum.update(block)


def _copy(source,cancelled):
    def encode(pending):
        with pending.open("wb") as dest:
            _stream(source,cancelled,dest=dest)
    return encode


def _snapshot_hashes(manifest,plan_id,originals):
    if not current_version(manifest):
        return {}
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        hashes = data["sha256"]
        if data["plan_id"]!=plan_id or not isinstance(hashes,dict) or set(hashes)!=originals:
            raise ValueError
        if not all(isinstance(h,str) and len(h)==64 for h in hashes.values()):
            raise ValueError
        return hashes
    except (ValueError,KeyError,TypeError) as exc:
        raise ValueError("原图快照校验记录损坏，无法恢复") from exc


class Artifacts:
    def __init__(self, plan, features, folder, stop, receipts, emit, *, level="standard",share=1):
        self.plan = plan
        self.features = features
        self.stage = folder
        self.stop = stop
        self.cancelled = stop.is_set
        self.level = level
        self.share = share
        self.receipts = receipts
        self.emit = emit
        self.records = {}
        self.consumed = {token for s in plan.steps.values() for group in s.groups for token in group}
        self.need_pixels = {token for s in plan.steps.values() if s.kind not in ("output","metadata_edit","rename")
                            for group in s.groups for token in group}
        self.numbers = {k:i for i,k in enumerate(plan.steps,1)}
        # saved → 覆盖上游时，主文件既是输入又是目标。已提交的条目不能再读入处理一次。
        self.replaced_inputs = set()
        self.resumed = {}
        self.needs_checkpoint = set()
        for step in plan.steps.values():
            for index,target in enumerate(step.targets):
                parent = target["replace_from"]
                if not parent:
                    continue
                upstream = plan.steps[parent]
                # 重命名主结果和 saved 都读同一份磁盘副本，覆盖其一后不得再读旧版本。
                aliases = {upstream.saved[index]}
                if upstream.kind == "rename":
                    aliases.add(upstream.results[index])
                if len(step.groups[index]) != 1 or step.groups[index][0] not in aliases:
                    continue
                token = step.results[index]
                if target["extra"] or (token in self.need_pixels and plan.artifacts[token]["ext"]!="png"):
                    self.needs_checkpoint.add(step.id)
                prior = receipts.get(target["path"])
                if prior and prior["node_id"]==step.id:
                    if prior["entry_id"]!=token or prior["aux"]:
                        raise ValueError("覆盖记录与节点输入不一致，请核对输出文件")
                    self.replaced_inputs.add(step.groups[index][0])
                    self.resumed[token] = prior

    def _checkpoint(self,step,index):
        return self.stage/str(self.numbers[step.id])/f"{index}.json"

    def _prepare_item(self,step,index):
        token = step.results[index]
        if token in self.resumed:
            prior = self.resumed[token]
            if current_version(prior["path"])!=prior["version"]:
                raise ValueError(f"已提交文件发生变化 {prior['path']}")
            if step.id not in self.needs_checkpoint:
                return artifact(prior["path"],result=prior)
            # JPG 等格式的下游需要合成前的像素。透明副本可能尚未提交。
            # 缺少原有暂存时不能改用有损成片或重新处理已覆盖的图。
            checkpoint = self._checkpoint(step,index)
            if not current_version(checkpoint):
                raise ValueError("已覆盖条目的中间结果缺失，请重新规划")
            record = json.loads(checkpoint.read_text(encoding="utf-8"))
            check_resources(record["versions"])
            return record
        record = self.stage_item(step,index)
        if step.id in self.needs_checkpoint:
            # 先持久化，后覆盖。只为无法从提交回执还原的覆盖节点增加写入。
            atomic_json(self._checkpoint(step,index),record)
        return record

    def check(self):
        if self.cancelled():
            raise InterruptedError("流程已取消")

    def _snapshot(self,source,copy,expected):
        original = source["path"]
        checksum = hashlib.sha256()
        record = artifact(copy)
        stamp = record["versions"][str(copy)]
        if expected and stamp:
            _stream(copy,self.cancelled,checksum=checksum)
            if checksum.hexdigest()!=expected or current_version(copy)!=stamp:
                raise ValueError(f"原图快照校验失败，已停止重试 {original}")
            return record,expected

        # 兼容冻结中断及旧版无摘要的运行。只能从未被覆盖且版本仍匹配的原件重新获取。
        if original in self.receipts or current_version(original)!=source["version"]:
            raise ValueError(f"原图快照或校验记录缺失，原图已变化，无法恢复 {original}")
        temp = copy.with_suffix(".pending")
        temp.unlink(missing_ok=True)
        try:
            with temp.open("xb") as dest:
                _stream(original,self.cancelled,dest=dest,checksum=checksum)
            self.check()
            if current_version(original)!=source["version"] or (expected and checksum.hexdigest()!=expected):
                raise ValueError(f"原图快照读入时发生变化 {original}")
            temp.replace(copy)
        finally:
            if temp.parent.resolve()==temp.parent:
                temp.unlink(missing_ok=True)
        return artifact(copy),checksum.hexdigest()

    def freeze(self):
        # 所有会替换原件的源先完成读取。各分支只读同一快照，后续写入不会改变其他分支的输入。
        snapshots = set(self.plan.snapshots)
        manifest = self.stage/"originals.json"
        directory = self.stage/"originals"
        hashes = _snapshot_hashes(manifest,self.plan.plan_id,snapshots) if snapshots else {}
        create_manifest = bool(snapshots) and not hashes
        if snapshots:
            check_folder(directory,self.stage)
            directory.mkdir(parents=True,exist_ok=True)
        frozen = {}
        for key,source in self.plan.sources.items():
            self.check()
            original = source["path"]
            if original in frozen:
                self.records[key] = frozen[original]
                continue
            path = Path(original)
            if original in snapshots:
                copy = directory/(str(len(frozen))+path.suffix)
                record,hashes[original] = self._snapshot(source,copy,hashes.get(original))
                if source.get("sha256") and hashes[original]!=source["sha256"]:
                    raise ValueError(f"原图内容已变更 {original}")
            else:
                if current_version(original)!=source["version"]:
                    raise ValueError(f"原图内容已变更 {original}")
                if source.get("sha256"):
                    checksum = hashlib.sha256()
                    _stream(original,self.cancelled,checksum=checksum)
                    if checksum.hexdigest()!=source["sha256"] or current_version(original)!=source["version"]:
                        raise ValueError(f"原图内容已变更 {original}")
                record = artifact(path)
            frozen[original]=self.records[key]=record
        if create_manifest:
            # 全部快照校验信息落盘后才允许调度第一个覆盖节点。
            self.check()
            atomic_json(manifest,{"plan_id":self.plan.plan_id,"sha256":hashes})

    def _target(self, step, index):
        """从当前输入记录创建暂存目标。预算探测时也只读，不创建目录或清理检查点。"""
        group = step.groups[index]
        ext = self.plan.artifacts[step.results[index]]["ext"]
        incoming = self.records[group[0]]
        use_encoded = step.kind in ("metadata_edit","output")
        source = _read(incoming,"encoded" if use_encoded else "pixel")
        root = self.stage/str(self.numbers[step.id])
        encoded = root/f"{index}.{ext}"
        extra = str(root/f"{index}-matte.png") if step.options.get("keep_matting") else None
        members = []
        if step.kind=="img2doc":
            for token in group:
                f = _read(self.records[token])
                members.append(DocumentInput(token,f,file_stamp(f),self.plan.match_path(token)))
        return OutputTarget(step.results[index],source,index+1,str(encoded),extra,ext,False,(),str(root),
                              file_stamp(source),None,None,tuple(members))

    def stage_item(self, step, index):
        if step.kind == "rename":
            return self.records[step.groups[index][0]]
        target = self._target(step,index)
        root,encoded = Path(target.root),Path(target.path)
        source,ext = target.source,target.format
        label = self.plan.match_path(step.groups[index][0])
        options = step.options
        if step.kind == "basic_process":
            options = for_size(options, index % size_count(options))
        if step.kind=="output" and (ext in ("pdf","pptx","docx") or
                not is_raw_path(source) and detect_true_format(io_path(source))==ext):
            return self.records[step.groups[index][0]]
        root.mkdir(parents=True,exist_ok=True)
        if step.id in self.needs_checkpoint:
            # 该条目尚未提交。重试时仅清理本条目残留，保留其他条目的恢复副本。
            check_folder(root,self.stage)
            for pending in (encoded,root/f"{index}-matte.png",root/f"{index}-rgba.png"):
                pending.unlink(missing_ok=True)
        controls = {"confirm_overwrite":False,"cancelled":self.cancelled}
        if step.kind=="img2doc":
            result = save_document(target,options,**controls)
            return artifact(encoded,result=result)
        if step.kind=="metadata_edit":
            result = save_metadata(target,options,original_name=label,**controls)
            return artifact(encoded,result=result)
        with load_source(source) as image:
            self.check()
            if step.kind=="output":
                details,warnings={},[]
                commit_file(target,lambda f:encode_image(image,f,ext,{},details,warnings),**controls)
                return artifact(encoded,result={"format":ext,"width":image.width,"height":image.height,
                                                "warnings":warnings,"details":details})
            if step.kind=="transparent_image":
                with self.features.compute if options["enable_matting"] else nullcontext():
                    self.check()
                    if options["enable_matting"]:
                        prepare_matting_device(options)
                    output,info = TransparentImageProcessor().process(image,options.copy())
                info["color_conversion"] = image.info["color_conversion"]
                return self._save_transparent(target,output,info,options)
            output,info = self.features.transform(step.kind,image,options,label,index+1,self.cancelled)
            saved_pixels = []
            result = save_processed(output,target,options,info,saved_pixels=saved_pixels,**controls)
            return self._pixels(target,saved_pixels[0] if saved_pixels else output,result)

    def _save_transparent(self,target,output,info,options):
        result = write_result(target,output,info,options,cancelled=self.cancelled)
        if target.extra and not result.get("matting_path"):
            self.check()
            raise ValueError("无法生成透明副本")
        info.pop("matting_keep_path",None)
        return self._pixels(target,output,result)

    def _pixels(self,target,output,result):
        # result 保留合成前的 RGBA。saved 和末端输出采用原处理器编码，避免二次有损压缩。
        pixels = target.path
        if target.format!="png" and target.entry_id in self.need_pixels:
            pixels = Path(target.root)/f"{target.order-1}-rgba.png"
            save_image(output,{"output_format":"png"},pixels)
        return artifact(pixels,target.path,target.extra,result)

    def _commit(self,step,index,record,aux=False):
        target = step.targets[index]
        before = target["extra_version" if aux else "version"]
        path = target["extra" if aux else "path"]
        prior = self.receipts.get(path)
        if prior and prior["node_id"]==step.id:
            if current_version(path)!=prior["version"]:
                raise ValueError(f"已提交文件发生变化 {path}")
            return
        if not aux and target["replace_from"]:
            if not prior or prior["node_id"]!=target["replace_from"]:
                raise ValueError("上游提交记录缺失，拒绝覆盖")
            before = prior["version"]
        existing = file_stamp(path)
        if version(existing)!=before:
            raise ValueError(f"预留目标已变化，请重新规划 {path}")
        token = step.results[index]
        source = _read(record,"extra" if aux else "encoded")
        item = OutputTarget(token,source,index+1,path,None,Path(path).suffix[1:],target["overwrite"],(),
                            target["root"],file_stamp(source),existing,None)
        self.emit("committing",step.id,{"path":path,"before":before,"entry_id":token,"aux":aux})
        if step.kind == "rename":
            # 复制现有编码，包含 RAW。写出路径只允许新建，编码器的 RAW 禁写规则保持不变。
            dest, root = Path(path), Path(item.root)
            # 恢复时上游成片可能保留 .JPEG，而未提交的暂存件使用 .jpg。
            if (item.overwrite or existing or
                    normalize_format_name(dest.suffix) != normalize_format_name(Path(source).suffix)):
                raise ValueError("重命名节点仅支持另存副本")
            check_folder(dest.parent, root)
            io_path(dest.parent).mkdir(parents=True, exist_ok=True)
            check_folder(dest.parent, root)
            copy_verified(Path(source), dest, record["versions"][source], self.check)
        else:
            commit_file(item,_copy(source,self.cancelled),confirm_overwrite=target["overwrite"],cancelled=self.cancelled)
        receipt = {"path":path,"version":current_version(path),"entry_id":token,"aux":aux,
                   "order":index+1,"sources":[self.plan.artifacts[k]["label"] for k in step.groups[index][:20]],
                   "count":len(step.groups[index]),"format":item.format,
                   **({k:record["result"].get(k) for k in ("width","height","pages")} if not aux else {})}
        self.receipts[path] = {**receipt,"node_id":step.id}
        self.emit("committed",step.id,receipt)

    def _release_item(self,step,record):
        # 已保存目录的消费者读取正式成片。没有主结果消费者时不必等整批结束才释放暂存。
        # 输出保存节点可能复用输入记录，绝不删除其他节点的文件或已提交的路径。
        root = self.stage/str(self.numbers[step.id])
        try:
            for name in record["versions"]:
                path = Path(name)
                if path.parent==root and root.resolve()==root:
                    path.unlink(missing_ok=True)
        except OSError:
            logging.debug("暂存仍被占用，留到节点完成时清理",exc_info=True)

    def process(self,step):
        check_resources(step.resources)
        records = {}
        # 重写上游或原图时逐条核对回执和恢复点。其他条目先独立生成私有暂存，
        # 仅由当前节点线程按清单顺序提交，其他节点仍只能读取完整成功的节点。
        parallel = self.level!="off" and len(step.groups)>1 and not any(t["overwrite"] for t in step.targets)

        def cost(index,budget):
            try:
                target = self._target(step,index)
            except (OSError,ValueError):
                # 将输入异常留给该条目的正式执行，避免越过前序已经派发的条目。
                return budget
            return image_cost(target,budget,feature=step.kind,options=step.options)

        def begin(index):
            group = step.groups[index]
            self.check()
            key = step.results[index]
            check_resources(step.resources)
            label = self.plan.artifacts[group[0]]["label"]
            self.emit("processing",step.id,{"entry_id":key,"order":index+1,"total":len(step.groups),
                        "source":label,"count":len(group),"path":step.targets[index]["path"] if step.targets else ""})

        def prepare(index,gate):
            self.check()
            with matting_context(source="workflow", node_id=step.id, entry_id=step.results[index], stop=self.stop):
                return self._prepare_item(step,index)

        def load(index):
            self.check()
            return load_source(_read(self.records[step.groups[index][0]]))

        def save(index,output,details,gate):
            self.check()
            target = self._target(step,index)
            Path(target.root).mkdir(parents=True,exist_ok=True)
            return self._save_transparent(target,output,details,step.options)

        def settle(index,started,record,error):
            if error is not None:
                raise error
            self.check()
            check_resources(step.resources)
            key = step.results[index]
            label = self.plan.artifacts[step.groups[index][0]]["label"]
            if key in self.consumed:
                records[key] = record
            if step.targets:
                self._commit(step,index,record)
                target = step.targets[index]
                if target["extra"]:
                    self._commit(step,index,record,True)
                saved = step.saved[index]
                if step.kind == "rename" and key in self.consumed:
                    # 上游节点成功后可以清理自己的暂存，后续分支须从新文件读取。
                    records[key] = artifact(target["path"],result=record["result"])
                if saved in self.consumed:
                    records[saved] = artifact(target["path"],result=record["result"])
                if key not in self.consumed and step.id not in self.needs_checkpoint and key not in self.resumed:
                    self._release_item(step,record)
            details = record["result"]
            info = details.get("details",{})
            self.emit("processed",step.id,{"entry_id":key,"order":index+1,"total":len(step.groups),
                      "source":label,"width":details.get("width"),"height":details.get("height"),
                      "pages":details.get("pages"),"warnings":details.get("warnings",[])[:10],
                      "backend":info.get("backend",""),
                      **{k:info[k] for k in ("quality","bytes","target_bytes","original_encoding") if k in info},
                      **({"matting_batch":info["matting_batch"]} if "matting_batch" in info else {})})

        matting = None
        if parallel and step.kind=="transparent_image":
            matting = MattingPipeline(compute=self.features.compute,load=load,save=save)
        with matting_context(source="workflow", node_id=step.id):
            run_ordered(range(len(step.groups)),begin,prepare,settle,self.stop,parallel=parallel,level=self.level,
                        feature=step.kind,options=step.options,share=self.share,cost=cost,matting=matting)
        self.check()
        return records
