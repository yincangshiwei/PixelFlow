"""无界面文档抽图。外部引用与容器解包分两步，宿主确认后按一次性编号解析。"""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import ipaddress
import os
import re
import socket
import time
from pathlib import Path
from urllib.parse import unquote, unquote_to_bytes, urljoin, urlsplit, urlunsplit
from uuid import uuid4
from zipfile import ZipFile

from PIL import Image

from services.common.importing.html_extractor import _cf_html_source_url, _extract_image_refs_from_html
from services.common.importing.refs import _file_uri_to_local_path
from services.common.importing.resolver import _read_html_file_text
from services.contracts.import_entry import ImportSource as Source
from .paths import io_path, resolved_path

MAX_IMAGE = 64 * 1024 * 1024
MAX_DOCUMENT = 256 * 1024 * 1024
MAX_ITEMS = 2000
MAX_REFERENCES = 128
MAX_HTML = 16 * 1024 * 1024
EXTENSIONS = {"PNG":"png","JPEG":"jpg","WEBP":"webp","GIF":"gif","BMP":"bmp",
              "TIFF":"tiff","AVIF":"avif","ICO":"ico","HEIF":"heif"}


def _remote(url):
    """只连接本次解析并检查过的公网地址。重定向到其他目标需要再次授权。"""
    parsed = urlsplit(url)
    secure = parsed.scheme == "https"
    port = parsed.port or (443 if secure else 80)
    if (not parsed.hostname or parsed.scheme not in ("http","https")
            or parsed.username is not None or port not in (80,443)):
        raise ValueError("外链仅支持无凭据的 HTTP(S) 常用端口")
    addresses = socket.getaddrinfo(parsed.hostname,port,type=socket.SOCK_STREAM)
    address = next((a[4][0] for a in addresses if ipaddress.ip_address(a[4][0]).is_global),None)
    if not address:
        raise ValueError("外链未指向公网地址")
    client = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    conn = client(parsed.hostname,port,timeout=12)
    conn._create_connection = lambda _, timeout, source_address: socket.create_connection(
        (address,port),timeout,source_address)
    try:
        conn.request("GET",urlunsplit(("","",parsed.path or "/",parsed.query,"")),
                     headers={"Accept":"image/*","User-Agent":"PixelFlow Desktop"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"远程图片返回 HTTP {response.status}，未跟随跳转")
        return response.read(MAX_IMAGE+1)
    finally:
        conn.close()


def _read_bytes(path):
    path = io_path(path)
    if path.stat().st_size > MAX_IMAGE:
        raise ValueError("图片文件超过 64 MB")
    with path.open("rb") as file:
        return file.read(MAX_IMAGE+1)


class Extractor:
    def __init__(self, data):
        self.cache = data.resolve()/"cache/imports"
        self.clipboard = data.resolve()/"cache/clipboard"
        self.pending = {}
        self.begin()

    def begin(self):
        self.pending.clear()
        self.remaining = MAX_DOCUMENT * 2
        self.count = 0

    def cleanup(self, keep):
        """仅回收有内容指纹的过期缓存。精确跳过仍被会话、工作流或预设引用的文件。"""
        for folder in (self.cache,self.clipboard):
            if not folder.is_dir() or folder.resolve() != folder:
                continue
            for path in folder.iterdir():
                try:
                    if (path.is_file() and path.resolve() == path and str(path) not in keep
                            and re.fullmatch(r"[a-f0-9]{64}\.(png|html|jpe?g|gif|webp|avif|ico|tiff|heif|bmp)",path.name)
                            and path.stat().st_mtime < time.time()-7*86400
                            and hashlib.sha256(_read_bytes(path)).hexdigest() == path.stem):
                        path.unlink()
                except (OSError,ValueError):
                    continue

    def save(self, raw, origin, kind):
        if not raw or len(raw)>MAX_IMAGE:
            raise ValueError("图片为空或超过 64 MB")
        self.remaining -= len(raw)
        self.count += 1
        if self.remaining < 0 or self.count > MAX_ITEMS:
            raise ValueError("本次抽图超过 512 MB 或 2000 项，请分批导入")
        with Image.open(io.BytesIO(raw)) as im:
            suffix = EXTENSIONS.get(im.format)
            if not suffix or (Image.MAX_IMAGE_PIXELS and im.width*im.height>Image.MAX_IMAGE_PIXELS):
                raise ValueError("图片格式或解码尺寸不受支持")
            im.load()
            # 不同容器转码过的同一幅图按实际像素去重，文件仍保留原编码和色彩信息。
            digest = hashlib.sha256(str(im.size).encode())
            digest.update(im.info.get("icc_profile") or b"")
            for y in range(0,im.height,128):
                band = im.crop((0,y,im.width,min(y+128,im.height)))
                digest.update(band.convert("RGBA").tobytes())
        key = hashlib.sha256(raw).hexdigest()
        path = self.cache/(key+"."+suffix)
        if path.resolve() != path:
            raise ValueError("抽图缓存路径已重定向")
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists():
            if hashlib.sha256(_read_bytes(path)).hexdigest()!=key:
                raise ValueError("已有缓存已被修改，拒绝覆盖")
        else:
            try:
                with path.open("xb") as file:
                    file.write(raw)
            except Exception:
                if path.is_file() and path.resolve() == path and path.stat().st_size != len(raw):
                    path.unlink(missing_ok=True)
                raise
        return path,kind,origin,digest.hexdigest()

    def _ref(self, text, origin, source, page_url):
        ref = text.strip()
        if ref.lower().startswith("data:image/"):
            head,sep,blob = ref.partition(",")
            if not sep:
                raise ValueError("无效的内嵌图数据")
            raw = (base64.b64decode("".join(blob.split()),validate=True)
                   if ";base64" in head.lower() else unquote_to_bytes(blob))
            return self.save(raw,origin,Source.HTML_EXTRACT)
        if not ref.isprintable() or len(ref)>8192:
            raise ValueError("图片引用过长或包含控制字符")
        if ref.startswith("//"):
            ref = "https:"+ref
        if page_url.startswith(("https://","http://")):
            ref = urljoin(page_url,ref)
        parsed = urlsplit(ref)
        if parsed.scheme in ("http","https"):
            if parsed.username is not None or not parsed.hostname:
                raise ValueError("外部图片地址含凭据或没有主机名")
            location = urlunsplit((parsed.scheme,parsed.netloc,parsed.path,"",""))
            kind = "remote"
        else:
            if parsed.scheme == "file":
                value = _file_uri_to_local_path(ref)
            elif not parsed.scheme or Path(ref).is_absolute():
                value = unquote(ref.split("#")[0].split("?")[0])
            else:
                value = None
            if not value or value.startswith(("\\\\","//")) or "\0" in value:
                raise ValueError("不支持该本地引用")
            path = Path(value)
            if not path.is_absolute():
                if source.parent == self.clipboard:
                    raise ValueError("剪贴板相对路径缺少页面地址")
                path = source.parent/path
            location = ref = os.path.abspath(path)
            kind = "local"
        if len(self.pending)>=MAX_REFERENCES:
            raise ValueError("本批外部图片引用超过 128 项")
        key = uuid4().hex
        self.pending[key] = (ref,{"id":key,"location":location,"origin":origin,"kind":kind})
        return None

    def refs(self):
        return [info for _,info in self.pending.values()]

    def resolve(self, ids, skip):
        if len(ids)!=len(set(ids)) or any(key not in self.pending for key in ids):
            raise ValueError("图片引用已过期，请重新导入")
        deadline = time.monotonic()+45
        for key in ids:
            ref,info = self.pending.pop(key)
            try:
                if info["kind"] == "remote":
                    if time.monotonic() > deadline:
                        raise ValueError("本批下载超时，请分批导入")
                    data = _remote(ref)
                    source = Source.REMOTE_DOWNLOAD
                else:
                    path = Path(ref)
                    if not io_path(path).is_file() or resolved_path(path)!=path:
                        raise ValueError("外部图片不存在或被重定向")
                    data = _read_bytes(path)
                    source = Source.HTML_EXTRACT
                yield self.save(data,info["origin"]+" · "+info["location"],source)
            except Exception as exc:
                skip(info["location"],str(exc))

    def extract(self, path, skip):
        ext = path.suffix.lower()
        origin = str(path) if path.parent != self.clipboard else "剪贴板网页"
        file_path = io_path(path)
        if file_path.stat().st_size > MAX_DOCUMENT:
            raise ValueError("文档超过 256 MB")
        if ext == ".docx":
            with ZipFile(file_path) as doc:
                for member in doc.infolist():
                    if not member.filename.startswith("word/media/") or member.is_dir():
                        continue
                    try:
                        if member.file_size > MAX_IMAGE or member.file_size > self.remaining:
                            raise ValueError("嵌入文件过大")
                        yield self.save(doc.read(member),origin+" · "+member.filename,Source.DOCX_EXTRACT)
                    except Exception as exc:
                        skip(origin+" · "+member.filename,str(exc))
        elif ext == ".pdf":
            from pypdf import PdfReader
            with file_path.open("rb") as file:
                reader = PdfReader(file,strict=False)
                if reader.is_encrypted:
                    raise ValueError("PDF 已加密，请先提供可读取的文档")
                for number,page in enumerate(reader.pages,1):
                    label = f"{origin} · 第 {number} 页"
                    for key in page.images.keys():
                        try:
                            yield self.save(page.images[key].data,label,Source.PDF_EXTRACT)
                        except Exception as exc:
                            skip(label,str(exc))
        else:
            if file_path.stat().st_size>MAX_HTML:
                raise ValueError("HTML 超过 16 MB")
            text = _read_html_file_text(file_path)
            url = _cf_html_source_url(text)
            for ref in _extract_image_refs_from_html(text)[:MAX_ITEMS]:
                try:
                    item = self._ref(ref,origin,path,url)
                    if item:
                        yield item
                except Exception as exc:
                    skip(origin,str(exc))
