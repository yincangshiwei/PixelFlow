"""A02 只生成本批勾选建议。文件、转正后的画面和近似候选分别判断。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from core.diagnostics import describe_error, safe_text
from core.image_io import is_raw_path
from engine.adapters.paths import io_path
from engine.adapters.state import current_version
from engine.adapters.transparent import load_source
from engine.domain.output import OutputSource


@dataclass
class _Picture:
    """同一画面只存一份特征。copies 按字节内容记录最先导入的那一份。"""
    width: int
    height: int
    clarity: float
    thumbnail: np.ndarray | None
    members: list[dict] = field(default_factory=list)
    copies: dict[bytes, str] = field(default_factory=dict)

    @property
    def quality(self):
        # 分辨率相差不大时更倾向于清晰的版本，限制噪点对推荐的影响。
        return (self.width * self.height) ** .25 * (8 + min(self.clarity, 96)) ** .5


def _file_digest(path: Path, check: Callable):
    digest = sha256()
    with path.open('rb') as stream:
        while block := stream.read(4 << 20):
            digest.update(block)
            if len(block) == 4 << 20:
                check()
    return digest.digest()


def _visible_digest(image: Image.Image, check: Callable):
    digest = sha256(str(image.size).encode())
    step = max(1, (1 << 20) // image.width)
    for y in range(0, image.height, step):
        check()
        with image.crop((0, y, image.width, min(y + step, image.height))) as band:
            alpha = band.getchannel("A")
            if alpha.getextrema()[0] == 0:
                band.paste((0, 0, 0, 0), mask=alpha.point([255] + [0] * 255))
            digest.update(band.tobytes())
    return digest.digest()


def _bytes_only_size(path: Path):
    # load_source 归一为一帧 8 位 RGBA，不能据此推断其它帧或高位深原片相同。
    if is_raw_path(path):
        with load_source(path) as image:
            return image.size
    with Image.open(path) as header:
        if Image.MAX_IMAGE_PIXELS and header.width * header.height > Image.MAX_IMAGE_PIXELS:
            raise ValueError("图片超过安全像素上限")
        # Pillow 的彩色 16 位 PNG 在读到模式时已显示 RGB/RGBA，原始位深仍在解码参数中。
        high_depth = (header.format == "PNG" and any(";16" in str(t.args) for t in header.tile)
                      or header.format == "TIFF" and max(header.tag_v2.get(258, (8,))) > 8)
        if (getattr(header, "is_animated", False) or header.format in ("ICO", "MPO")
                or high_depth or header.mode.startswith(("I", "F"))):
            header.load()
            return header.size


def _features(image: Image.Image):
    # 固定比较尺度，清晰度取灰度拉普拉斯均方根。灰底避免把隐藏 RGB 当作纹理。
    with image.resize((192, 192), Image.Resampling.BILINEAR) as small:
        gray = Image.new("L", small.size, 128)
        gray.paste(small.convert("L"), mask=small.getchannel("A"))
        a = np.asarray(gray, dtype=np.float32)
        edges = a[2:, 1:-1] + a[:-2, 1:-1] + a[1:-1, 2:] + a[1:-1, :-2] - 4 * a[1:-1, 1:-1]
        clarity = round(float(np.sqrt(np.mean(edges ** 2))), 2)
        thumb = small.resize((32, 32), Image.Resampling.BOX).convert("RGBa")
        return clarity, np.asarray(thumb)


def _inspect(path, content, pictures, check):
    if size := _bytes_only_size(path):
        return (True, content), _Picture(*size, 0.0, None)
    with load_source(path) as image:
        key = (False, _visible_digest(image, check))
        picture = pictures.get(key)
        if picture is None:
            picture = _Picture(image.width, image.height, *_features(image))
        return key, picture


def _read(source: OutputSource, by_content: dict, pictures: dict, check: Callable):
    path = io_path(source.path)
    if not source.source_version or current_version(source.path) != source.source_version:
        raise ValueError("源文件已变更，请刷新素材")
    content = _file_digest(path, check)
    key, picture = by_content.get(content) or _inspect(path, content, pictures, check)
    if current_version(source.path) != source.source_version:
        raise ValueError("源文件已变更，请刷新素材")
    pictures[key] = picture
    by_content[content] = (key, picture)
    first = not picture.members
    same = picture.copies.setdefault(content, source.entry_id)
    row = dict(entry_id=source.entry_id, width=picture.width, height=picture.height,
               clarity=picture.clarity, bytes_only=picture.thumbnail is None, keep=first,
               match="unique", group=0)
    if not first:
        if same != source.entry_id:
            row.update(match="file", peer=same)
        else:
            row.update(match="pixels", peer=picture.members[0]["entry_id"])
    picture.members.append(row)
    return row


def _similar(pictures: list[_Picture], threshold: int, check: Callable):
    """按推荐顺序找直接匹配的候选，避免传递合并。分块粗筛的均值误差是整图误差的下界。"""
    if not pictures:
        return
    ratio = np.asarray([p.width / p.height for p in pictures])
    coarse = np.empty((len(pictures), 4, 4, 4), dtype=np.float32)
    variance = np.empty(len(pictures), dtype=np.float32)
    for i, p in enumerate(pictures):
        if i % 64 == 0:
            check()
        values = p.thumbnail.astype(np.float32)
        coarse[i] = values.reshape(4, 8, 4, 8, 4).mean(axis=(1, 3))
        variance[i] = values.var(axis=(0, 1)).sum()
    means = coarse.mean(axis=(1, 2))
    available = np.ones(len(pictures), dtype=bool)
    limit = ((100 - threshold) * 2.55) ** 2 * 3
    for i, picture in enumerate(pictures):
        if not available[i]:
            continue
        check()
        candidates = []
        for start in range(i + 1, len(pictures), 1024):
            region = slice(start, start + 1024)
            idx = start + np.flatnonzero(available[region] &
                                         (np.abs(ratio[region] / ratio[i] - 1) <= .02))
            if not idx.size:
                continue
            error = np.sum((coarse[idx] - coarse[i]) ** 2, axis=3).mean(axis=(1, 2))
            idx = idx[error <= limit]
            for pos in range(0, len(idx), 64):
                check()
                block = idx[pos:pos + 64]
                values = np.stack([pictures[j].thumbnail for j in block])
                diff = values.astype(np.float32) - picture.thumbnail
                squared = np.sum(diff ** 2, axis=3).mean(axis=(1, 2))
                # 两张独立噪声图缩小后可能接近相同的灰色。扣除均值后还须有共同结构。
                residual = squared - ((means[block] - means[i]) ** 2).sum(axis=1)
                aligned = residual <= .5 * (variance[block] + variance[i]) + 1e-3
                for j, rms in zip(block[aligned], np.sqrt(squared[aligned] / 3)):
                    # 一组色卡可能只有极小的色差。近乎纯色时仅接受相同颜色的缩放。
                    if max(picture.clarity, pictures[j].clarity) < 1 and rms > 0:
                        continue
                    score = 100 - float(rms) / 2.55
                    if score >= threshold:
                        available[j] = False
                        candidates.append((pictures[j], min(99.9, round(score, 1))))
        yield picture, candidates


def normalize_dedupe(options: dict) -> dict:
    if not isinstance(options, dict) or options.keys() - {"similar", "threshold"}:
        raise ValueError("图片查重参数无效")
    similar, threshold = options.get("similar", True), options.get("threshold", 98)
    if type(similar) is not bool or type(threshold) is not int or not 85 <= threshold <= 99:
        raise ValueError("相似度阈值需为 85 至 99 的整数")
    return {"similar": similar, "threshold": threshold}


def analyze(tool: str, sources: list[OutputSource], options: dict, progress: Callable) -> list[dict]:
    if tool != "dedupe":
        raise ValueError("图片查重参数无效")
    rules = normalize_dedupe(options)
    rows, pictures, by_content = [], {}, {}
    done, total = 0, len(sources) * 2

    def check():
        progress(done, total)

    for source in sources:
        check()
        try:
            rows.append(_read(source, by_content, pictures, check))
        except InterruptedError:
            raise
        except Exception as exc:
            rows.append(dict(entry_id=source.entry_id, match="error", group=0, keep=True,
                             error=safe_text(describe_error(exc), 512)))
        done += 1
    check()
    # 组号只给重复组。画面相同的子组仍标明具体是哪一份的副本。
    ranked = sorted(pictures.values(), key=lambda p: p.quality, reverse=True)
    group = 0

    def record(leader, candidates):
        nonlocal done, group
        done += len(leader.members) + sum(len(other.members) for other, _ in candidates)
        if len(leader.members) > 1 or candidates:
            group += 1
            best = leader.members[0]
            best.update(match="best", reason="quality" if candidates else "order")
            for row in leader.members:
                row["group"] = group
            for other, score in candidates:
                other.members[0].update(match="similar", peer=best["entry_id"], similarity=score)
                for row in other.members:
                    row["group"] = group
        check()

    comparable = []
    for picture in ranked:
        if rules["similar"] and picture.thumbnail is not None:
            comparable.append(picture)
        else:
            record(picture, [])
    for leader, candidates in _similar(comparable, rules["threshold"], check):
        record(leader, candidates)
    progress(total, total)
    return rows
