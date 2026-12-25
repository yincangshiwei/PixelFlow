"""按文件身份分层缓存解码、抠图和裁边。只向宿主返回短期 PNG 引用。"""
import time
import hashlib
import json
from collections import OrderedDict
from pathlib import Path
from threading import Event, Lock, RLock
from uuid import uuid4

from PIL import Image

from core.image_processor import trim_transparent
from core.matting.interior import protect_interior
from core.matting.trace import matting_context
from core.processors.transparent_processor import TransparentImageProcessor
from engine.features.documents import PreviewPages
from .image_outputs import preview_encoding
from .state import current_version, version
from .paths import io_path
from .transparent import flatten_jpg, jpg_background, load_source, _SRGB_BYTES

TTL = 300
MAX_EDGE = 4096
MB = 1024 * 1024
BACKGROUND_EDGE = 1536
LAYER_EDGE = 1024
LAYER_PIXELS = 4 * 1024 * 1024


class Cache:
    """由单个预览工作线程使用。引用淘汰后允许当前计算继续使用返回值。"""
    def __init__(self, budget, release=lambda value: None, limit=4096):
        self.items = OrderedDict()
        self.budget = budget
        self.limit = limit
        self.release = release
        self.size = 0

    def sweep(self, need=0, *, single_budget=0):
        now = time.monotonic()
        while self.items:
            _, oldest, _ = next(iter(self.items.values()))
            fits = self.size + need <= self.budget and len(self.items)+bool(need) <= self.limit
            if now - oldest < TTL and (fits or (not need and len(self.items)==1 and self.size<=single_budget)):
                break
            value, _, amount = self.items.popitem(last=False)[1]
            self.size -= amount
            self.release(value)

    def get(self, key, build, measure, *, single_budget=0):
        self.sweep(single_budget=single_budget if key in self.items else 0)
        if key in self.items:
            value, _, amount = self.items.pop(key)
        else:
            value = build()
            amount = measure(value)
            if amount > max(self.budget, single_budget):
                return value
            self.sweep(amount)
            self.size += amount
        self.items[key] = (value, time.monotonic(), amount)
        return value

    def find(self, key):
        self.sweep()
        if key not in self.items:
            return None
        value, _, amount = self.items.pop(key)
        self.items[key] = (value, time.monotonic(), amount)
        return value

    def discard(self, key):
        if key in self.items:
            value, _, amount = self.items.pop(key)
            self.size -= amount
            self.release(value)

    def clear(self):
        while self.items:
            self.release(self.items.popitem()[1][0])
        self.size = 0


def _measure(image):
    return image.width * image.height * 4


def _thumbnail(image, edge, pixels):
    scale = min(edge / max(image.size), (pixels / (image.width * image.height)) ** .5)
    if scale >= 1:
        return image
    size = tuple(max(1, int(side * scale)) for side in image.size)
    return image.resize(size, Image.Resampling.LANCZOS, reducing_gap=3)


class Motion:
    """分层缩图只供拖动使用。等原图和外部资源复核通过后再与合成预览一同发布。"""
    def __init__(self, count, source_key):
        self.pixels = LAYER_PIXELS // count
        self.source_key = source_key
        self.background = None
        self.layers = {}
        self.disabled = False

    def __call__(self, index, layer, background):
        if self.disabled:
            return
        try:
            if self.background is None:
                # 位图底图由解码缓存持有且只读。页面将在原纸面上继续绘制，先留下干净的缩图。
                if self.source_key:
                    self.background = background
                else:
                    base = _thumbnail(background, BACKGROUND_EDGE, BACKGROUND_EDGE ** 2)
                    self.background = base.copy() if base is background else base
            self.layers[str(index)] = _thumbnail(layer, LAYER_EDGE, self.pixels)
        except (MemoryError, OSError, ValueError):
            self.disabled = True
            self.background = None
            self.layers.clear()

    def size(self):
        return sum(_measure(image) for image in self.layers.values()) + (
            _measure(self.background) if self.background is not None else 0)


def _motion(viewport, layers, source_key=None):
    if viewport.get("interactive") and not viewport.get("tile"):
        count = sum(layer["visible"] for layer in layers)
        if count:
            return Motion(count, source_key)


def _remove(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass  # 宿主可能还在读取；下次启动清理。


def _validate(path, expected, label):
    actual = current_version(path)
    if not actual:
        raise ValueError(f"{label}已移动或删除，请重新定位文件")
    if actual != expected:
        raise ValueError(f"{label}已修改或被覆盖，请刷新并核对文件")


class PreviewTask:
    """排队阶段取消 Future，计算阶段只通知本次请求，不直接关闭共享推理进程。"""
    def __init__(self, slot, revision):
        self.slot = slot
        self.revision = revision
        self.stopped = Event()
        self.future = None

    def cancel(self):
        self.stopped.set()
        if (future := self.future) is not None:
            future.cancel()

    def check(self):
        if self.stopped.is_set():
            raise InterruptedError("已取消预览")


class Previews:
    def __init__(self, data_dir, materials, journals, features):
        self.materials, self.journals = materials, journals
        self.features = features
        self.directory = data_dir / "cache" / "previews"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self._tasks_lock = Lock()
        self._tasks = set()
        self.images = Cache(192 * MB)
        self.outputs = Cache(256 * MB, lambda row: _remove(row[0]))
        self.pages = PreviewPages()
        for file in self.directory.glob("?" * 32 + ".png"):
            _remove(file)

    def register(self, slot, revision):
        task = PreviewTask(slot, revision)
        with self._tasks_lock:
            older = [t for t in self._tasks if slot and t.slot == slot]
            if any(t.revision > revision for t in older):
                raise InterruptedError("已丢弃过期预览")
            self._tasks.add(task)
        # Future.cancel() 可同步触发回调，不能持有任务锁或协议输出锁。
        for previous in older:
            if previous.revision < revision:
                previous.cancel()
            elif (future := previous.future) is not None:
                # 同版的原尺寸图块可复用正在计算的整图，仅替换排队中的请求。
                future.cancel()
        return task

    def forget(self, task):
        with self._tasks_lock:
            self._tasks.discard(task)
            task.future = None

    def cancel(self, slot=None, revision=None):
        with self._tasks_lock:
            jobs = [t for t in self._tasks if slot is None or (t.slot == slot and t.revision == revision)]
        for task in jobs:
            task.cancel()
        return {"cancelling": bool(jobs)}

    def close(self):
        self.cancel()
        with self.lock:
            self.images.clear()
            self.outputs.clear()
            self.pages.clear()

    def source(self, path, version):
        return self.images.get(("source", path, version), lambda: load_source(path), _measure)

    def transparent(self, image, options, key):
        details = {}
        if options["enable_matting"]:
            source = image
            key = (key, options["matting_model"], options["matting_refine"],
                   options["ben3_hypothesis"], options["matting_smart"])
            def infer():
                raw = {**options, "matting_protect_interior": False}
                with matting_context(source="preview"):
                    return TransparentImageProcessor().matting_many([source.copy()], [raw])[0]
            image, inference = self.images.get(key, infer, lambda pair: _measure(pair[0]))
            details.update(inference)
            if options["matting_protect_interior"]:
                key = (key, "protect_interior")
                image = self.images.get(key, lambda: protect_interior(source, image), _measure)
                details["matting_protect_interior"] = True
        if options["enable_trim"]:
            threshold = options["alpha_threshold"]
            image, bounds = self.images.get(
                (key, "trim", threshold), lambda: trim_transparent(image, threshold),
                lambda pair: _measure(pair[0]),
            )
            details["trim_bbox"] = bounds
        if options["enable_layout"]:
            image, layout = TransparentImageProcessor().process(image, {
                **options, "enable_matting": False, "enable_trim": False, "keep_matting": False,
            })
            details.update(layout)
        if options["output_format"] == "jpg":
            image = flatten_jpg(image, jpg_background(options))
        return image, details

    def cached(self, key, revision):
        row = self.outputs.find(key)
        if not row:
            return None
        path, stamp, info, parts = row
        try:
            # 一个底图可供多次移动复用。命中合成图时，子图也要续期并检查是否被替换。
            if current_version(path) == stamp and all(
                    (self.cached(tag, revision) or {}).get("resource_id") == token
                    for tag, token in parts.items()):
                return {**info,"revision":revision,"expires_at":int((time.time()+TTL)*1000)}
        except (OSError,ValueError):
            pass
        self.outputs.discard(key)
        return None

    def _document(self, entry_id, entry_ids, source_version, options, assets, viewport, revision, task):
        def snapshot():
            return self.pages.page(self.materials, entry_ids, entry_id, options, assets, task.stopped.is_set)

        page = snapshot()
        member = next(m for m in page.members if m.entry_id == entry_id)
        if version(member.stamp) != source_version:
            raise ValueError("原图已修改或被覆盖，请刷新并核对文件")
        original_size = self.pages.size(member)
        draft_key = _fingerprint(("img2doc", page.cache_key(), options, assets))
        output_key = _fingerprint((draft_key, viewport))
        if existing := self.cached(output_key, revision):
            # 同一页共享像素，返回的身份与尺寸仍对应发起请求的那一张。
            return {**existing, "version": source_version,
                    "details": {**existing["details"], "source_size": original_size}}

        motion = _motion(viewport, options["overlay_layers"]) if options["format"] != "DOCX" else None
        page_key = ("page", draft_key)
        if motion and (cached := self.images.find(page_key)) and cached[3] is None:
            # 从宫格进入单张时补充分层；随后缩放、切换同页素材及原尺寸图块继续复用。
            self.images.discard(page_key)

        def build():
            task.check()
            result = self.features.render_page(page, options, task.stopped.is_set, motion)
            task.check()
            return *result, motion

        image, details, fmt, parts = self.images.get(
            page_key, build, lambda row: _measure(row[0]) + (row[3].size() if row[3] else 0))
        for path, expected in assets.items():
            _validate(path, expected, "外部资源")
        _validate(member.path, source_version, "原图")
        if snapshot() != page:
            raise ValueError("排版素材已修改，请刷新并核对文件")
        task.check()
        return self.render(image, viewport, revision, fmt, source_version,
                           {**details, "source_size": original_size}, output_key, parts if motion else None)

    def request(self, feature_id, entry_id, source_version, revision, purpose, options,
                viewport, slot=None, order=1, entry_ids=None, page=0, *, task=None, base=None):
        if task is None:
            task = PreviewTask(slot, revision)
        source, = self.materials.select([entry_id])
        path = source.path
        with self.lock:
            task.check()
            _validate(path, source_version, "原图")
            if base is not None:
                path, source_version = base
                _validate(path, source_version, "编辑副本")
            key = (path, source_version)
            if feature_id != "img2doc" and self.pages.key is not None:
                self.pages.clear()
            if purpose == "draft":
                options = self.features.normalize(feature_id, options)
                self.features.preflight(feature_id, options)
                assets = self.features.resources(feature_id, options)
                if feature_id == "img2doc":
                    return self._document(entry_id, entry_ids or (), source_version, options, assets,
                                          viewport, revision, task)
                backend = self.features.runtime.snapshot(feature_id, options)
                if backend:
                    key += (_fingerprint(backend),)
                compress = feature_id == "basic_process" and options["enable_compress"]
                cache_options = options
                if compress and not viewport.get("encoding_preview", True):
                    # 宫格不试压。调节质量或字节目标时沿用相同的格式预览。
                    compress = False
                    cache_options = {k: v for k, v in options.items()
                                     if k not in {"compress_mode", "quality", "target_size_kb", "precision"}}
                # revision 和 slot 只用于丢弃过期请求，不改变渲染内容。
                draft_key = _fingerprint((key, feature_id, cache_options, assets, compress, order, page))
                output_key = _fingerprint((draft_key, viewport))
            else:
                output_key = _fingerprint((key,"source",viewport))
            if existing := self.cached(output_key, revision):
                return existing
            motion = None
            if purpose == "draft":
                if feature_id == "image_overlay":
                    motion = _motion(viewport, options["elements"], key)

                def build():
                    original = self.source(path, source_version)
                    task.check()
                    with matting_context(stop=task.stopped):
                        image, details, fmt = self.features.render(
                            self, feature_id, original, key, options, order, task.stopped.is_set, motion,
                        )
                    if compress:
                        image = preview_encoding(image, fmt, options, details, task.stopped.is_set, source=path)
                    task.check()
                    return image, details, fmt, original.size

                image_sr = feature_id == "upscale" and options["engine"] == "imagesr"
                if compress or image_sr:
                    # 图块直接裁已试压或推理的整图，避免每次平移重复执行。
                    # 大幅 ImageSR 结果可独占缓存，下一张图开始前释放。
                    image, details, fmt, source_size = self.images.get(
                        ("rendered", draft_key), build, lambda row: _measure(row[0]),
                        single_budget=4*(Image.MAX_IMAGE_PIXELS or 89478485) if image_sr else 0)
                else:
                    image, details, fmt, source_size = build()
                # 大图和模型推理期间，用户可能在外部改写图层或权重。
                for dependency, expected in assets.items():
                    _validate(dependency, expected, "外部资源")
                if backend and self.features.runtime.snapshot(feature_id, options) != backend:
                    raise ValueError("模型或放大运行时已变化，请重新预览")
            else:
                image = self.source(path, source_version)
                source_size = image.size
                details = {}
                fmt = Path(path).suffix[1:].lower()
            task.check()
            _validate(path, source_version, "原图")
            return self.render(image, viewport, revision, fmt, source_version,
                               {**details, "source_size": source_size}, output_key, motion)

    def open(self, feature_id, session_id, job_id, entry_id, output_version, artifact,
             viewport, revision=0, page=0, slot=None):
        record = self.journals[feature_id].result(session_id, job_id, entry_id)
        name, tag, label = {"main": ("path", "output_version", "成片"),
                            "matting": ("matting_path", "matting_version", "透明副本"),
                            "source": ("source", "source_version", "原图")}[artifact]
        path = record.get(name)
        if not path or record.get(tag) != output_version:
            raise ValueError(f"没有对应版本的{label}记录")
        return self.open_file(path,output_version,viewport,revision,page,
                              record if artifact=="main" else {},label)

    def open_file(self,path,output_version,viewport,revision,page,record,label="工作流成片"):
        with self.lock:
            _validate(path, output_version, label)
            key = _fingerprint((path,output_version,"result",page,viewport))
            if existing := self.cached(key,revision):
                return existing
            if record.get("pages"):
                from .documents import open_page
                image = self.images.get((path, output_version, page), lambda: open_page(io_path(path), page, record), _measure)
            else:
                image = self.source(path, output_version)
            fmt = Path(path).suffix[1:].lower()
            _validate(path, output_version, label)
            return self.render(image, viewport, revision, fmt, output_version, {},key)

    def _publish_motion(self, motion, parts):
        def publish(image, source_key=None):
            # 位图底图按已核验的文件版本复用，避免随位置变化再次缩放和编码。
            # 其余只对受限的小图取摘要，能区分页面占位重排、文字、字体、透明度等变化。
            tag = ("motion", source_key or (image.size, hashlib.sha256(image.tobytes()).digest()))
            resource = self.cached(tag, 0) or self.render(image, {"max_size": BACKGROUND_EDGE},
                                                         0, "png", "", {}, tag)
            parts[tag] = resource["resource_id"]
            return parts[tag]

        return {"background": publish(motion.background, motion.source_key),
                "layers": {index: publish(image) for index, image in motion.layers.items()}}

    def render(self, image, viewport, revision, fmt, version, details, key, motion=None):
        limit = viewport["max_size"]
        if not 1 <= limit <= MAX_EDGE:
            raise ValueError(f"预览最长边应在 1–{MAX_EDGE} 像素内")
        original = image.size
        if tile := viewport.get("tile"):
            x, y = tile["x"], tile["y"]
            width, height = tile["width"], tile["height"]
            if (not width or not height or max(width, height) > MAX_EDGE
                    or x + width > image.width or y + height > image.height):
                raise ValueError("局部校对范围超出图像或预览限制")
            image = image.crop((x, y, x + width, y + height))
        if max(image.size) > limit:
            ratio = limit / max(image.size)
            image = image.resize(tuple(max(1, round(edge * ratio)) for edge in image.size),
                                 Image.Resampling.LANCZOS, reducing_gap=3)
        token = uuid4().hex
        path = self.directory / f"{token}.png"
        try:
            image.save(path, "PNG", compress_level=1, icc_profile=_SRGB_BYTES)
            info = {"resource_id":token,"width":original[0],"height":original[1],
                    "pixel_width":image.width,"pixel_height":image.height,
                    "format":fmt,"version":version,"details":details}
            parts = {}
            if motion and motion.layers and len(motion.layers) + 2 <= self.outputs.limit:
                try:
                    info["motion"] = self._publish_motion(motion, parts)
                except (MemoryError, OSError, ValueError):
                    parts.clear()  # 分层失败时仍能查看和校准完整合成图。
            self.outputs.get(key, lambda: (path, current_version(path), info, parts),
                             lambda row: row[0].stat().st_size)
            if parts and not all(tag in self.outputs.items for tag in parts):
                info.pop("motion", None)
                parts.clear()
        except Exception:
            _remove(path)
            raise
        return {**info,"expires_at":int((time.time()+TTL)*1000),"revision":revision}


def _fingerprint(values) -> str:
    """运行时摘要还会参与成品预览键的 JSON 编码。"""
    packed = json.dumps(values, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(packed.encode("utf-8")).hexdigest()
