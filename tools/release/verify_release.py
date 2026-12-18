"""离线核验 Windows 发行包。请从可信源码运行，绝不启动待查程序或将 ZIP 解压到磁盘。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
import subprocess
import sys
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from engine.adapters.paths import io_path

PUBLIC_KEY = ROOT / "resources/author-public.pem"
PREFIX = b"PixelFlow-Release-v1\n"
MAX_SIZE = 2 * 1024**3
MAX_ENTRIES = 8192
MAX_DOCUMENT = 2 * 1024**2
RUNTIME = {"runtime", "models", "workspace"}
PROOF = {"release.origin", "release.origin.sig", "release.sha256"}

# 只向可信的 Node.js 传入原始字节，不加载目标目录中的模块或公钥。
VERIFY = """
const fs = require('node:fs'), crypto = require('node:crypto')
const key = crypto.createPublicKey(fs.readFileSync(process.argv[1]))
const ok = key.asymmetricKeyType === 'rsa' && crypto.verify('sha256', fs.readFileSync(0),
    {key, padding: crypto.constants.RSA_PKCS1_PSS_PADDING, saltLength: 32},
    Buffer.from(process.argv[2], 'hex'))
process.exitCode = ok ? 0 : 1
"""


def require(valid, reason):
    if not valid:
        raise ValueError(reason)


def check_name(name):
    parts = name.split("/")
    require(len(parts) <= 64 and len(name) <= 1024
            and not re.search(r'[\\:*?"<>|\x00-\x1f]', name)
            and all(p and not p.endswith((" ", ".")) for p in parts),
            f"无效的发行文件路径 {name[:120]!r}")


def unique_pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "签名文件包含重复字段")
    return result


def authenticate(data, signature, kind):
    require(data.startswith(PREFIX) and 0 < len(signature) <= 1024, "签名或证明格式错误")
    require(PUBLIC_KEY.is_file(), "缺少可信仓库的 resources/author-public.pem")
    # Windows 查找裸命令时可能优先执行当前目录的程序。只接受 PATH 中的绝对路径。
    binary = "node.exe" if os.name == "nt" else "node"
    node = next((p / binary for p in map(Path, os.get_exec_path())
                 if p.is_absolute() and (p / binary).is_file()), None)
    require(node is not None, "核验需要 Node.js，请检查 PATH")
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("NODE_OPTIONS", "NODE_PATH")}
    result = subprocess.run([node, "-e", VERIFY, "--", PUBLIC_KEY, signature.hex()],
                            input=data, cwd=ROOT, env=env, capture_output=True, timeout=15)
    require(result.returncode == 0, "作者签名验证失败，请核对可信公钥及证明来源")
    proof = json.loads(data[len(PREFIX):].decode("utf-8"), object_pairs_hook=unique_pairs)
    require(isinstance(proof, dict) and proof.get("kind") == kind, "签名证明用途不匹配")
    for field in ("product", "version", "releaseId", "issuedAt"):
        value = proof.get(field)
        require(isinstance(value, str) and value.isprintable() and 0 < len(value) <= 128,
                f"无效的签名字段 {field}")
    files = proof.get("files")
    require(isinstance(files, dict) and 0 < len(files) <= MAX_ENTRIES, "签名文件清单无效")
    for name, digest in files.items():
        check_name(name)
        require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), "签名摘要格式错误")
    print(f"已验签的{'发行收据' if kind == 'artifacts' else '程序清单'}　"
          f"{proof['product']} {proof['version']}　发行编号 {proof['releaseId']}　{proof['issuedAt']}")
    return proof


def regular(path, directory=False):
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISREG(info.st_mode) or directory and stat.S_ISDIR(info.st_mode)),
            f"拒绝链接或特殊文件 {path.name!r}")
    return info


def read_document(path, limit=MAX_DOCUMENT, package=None):
    if package is None:
        require(regular(path).st_size <= limit, "签名文件过大")
        source = path.open("rb")
    else:
        require(path in package.namelist() and package.getinfo(path).file_size <= limit,
                f"缺少 {path} 或文件过大")
        source = package.open(path)
    with source as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, "签名文件过大")
    return data


def check_receipt(stream, receipt, suffix):
    doc = authenticate(read_document(receipt), read_document(Path(str(receipt) + ".sig"), 1024),
                       "artifacts")
    candidates = [(name, value) for name, value in doc["files"].items()
                  if "/" not in name and name.lower().endswith(suffix)]
    require(len(candidates) == 1, "收据中未找到唯一对应的发行文件")
    name, expected = candidates[0]
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"收据原文件名 {name}　待查文件 SHA-256 {digest}")
    if digest != expected:
        print("整包摘要与收据不一致")
    return doc, digest == expected


def expected_files(path, receipt=None, package=None):
    sig_path = Path(str(path) + ".sig") if package is None else path + ".sig"
    data = read_document(path, package=package)
    signature = read_document(sig_path, 1024, package=package)
    doc = authenticate(data, signature, "application")
    if receipt:
        require(all(doc[k] == receipt[k] for k in ("product", "version", "releaseId", "issuedAt")),
                "收据与程序清单的发行信息不符")
    expected = doc["files"].copy()
    must = {doc["product"] + ".exe", "resources/app/LICENSE", "resources/app/dist/product.json",
            "resources/app/dist/main.mjs"}
    require(must <= expected.keys() and not PROOF.intersection(expected)
            and not any(n.split("/")[0].casefold() in RUNTIME for n in expected),
            "签名程序清单缺少核心文件或包含保留路径")
    expected["release.origin"] = hashlib.sha256(data).hexdigest()
    expected["release.origin.sig"] = hashlib.sha256(signature).hexdigest()
    # 与 windows.py 的 sorted(Path) 一致。不可相信包内可重写的 release.sha256。
    outer = "".join(f"{expected[k]}  {k}\n" for k in sorted(expected, key=PureWindowsPath))
    expected["release.sha256"] = hashlib.sha256(outer.encode("utf-8")).hexdigest()
    return expected


def directories(expected):
    return {name[:i] for name in expected for i, c in enumerate(name) if c == "/"}


def directory_entries(folder, expected):
    # 只进入签名覆盖的程序目录，未知目录仅报目录名，绝不扫描用户的工作区、模型或图片。
    folders = directories(expected)
    pending = [(folder, "")]
    while pending:
        base, prefix = pending.pop()
        with os.scandir(base) as entries:
            for item in entries:
                name = prefix + item.name
                if not prefix and item.name.casefold() in RUNTIME and item.is_dir(follow_symlinks=False):
                    continue
                path = Path(item.path)
                info = regular(path, directory=True)
                if stat.S_ISDIR(info.st_mode):
                    if name in folders:
                        pending.append((path, name + "/"))
                    else:
                        yield name + "/", 0
                else:
                    yield name, info.st_size


def compare(expected, entries, open_file):
    seen = set()
    total = 0
    changed = []
    for name, size in entries:
        require(len(seen) < MAX_ENTRIES, "程序文件过多")
        seen.add(name)
        if name in expected:
            total += size
            require(total <= MAX_SIZE, "程序文件总量过大")
            with open_file(name) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected[name]:
                    changed.append(name)
    missing, extra = expected.keys() - seen, seen - expected.keys()
    count = len(expected) - len(PROOF)
    matched = count - len((missing | set(changed)) - PROOF)
    print(f"与签名记录一致的程序文件 {matched}/{count} 个（另核对两份清单和一份签名）")
    for label, names in (("缺失", missing), ("改动", changed), ("额外", extra)):
        for name in sorted(names):
            print(label, repr(name))
    if missing or extra or changed:
        return False
    print(f"程序清单及全部 {len(expected)} 个文件一致")
    return True


def check_zip(stream, receipt, reference):
    # 现行打包器产出无注释、单卷、小于 2 GiB 的 ZIP。先限制中央目录，避免大对象分配。
    stream.seek(-22, os.SEEK_END)
    offset = stream.tell()
    magic, disk, start, count, total, size, pos, comment = struct.unpack("<4s4H2IH", stream.read(22))
    require(magic == b"PK\x05\x06" and not (disk or start or comment) and count == total <= MAX_ENTRIES
            and size <= 4 * 1024**2 and pos + size == offset, "非标准便携包或 ZIP 目录过大")
    with zipfile.ZipFile(stream) as package:
        require(len(package.infolist()) == total, "ZIP 条目数不一致")
        entries = {}
        for info in package.infolist():
            name = info.orig_filename
            key = name.removesuffix("/")
            check_name(key)
            require(name == info.filename and key.casefold() not in entries
                    and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)
                    and (not info.is_dir() or info.file_size == 0)
                    and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                    f"可疑或重复的 ZIP 条目 {name!r}")
            entries[key.casefold()] = (name, info.file_size)
        expected = (expected_files(reference, receipt) if reference else
                    expected_files("release.origin", receipt, package))
        folders = {name + "/" for name in directories(expected)}
        return compare(expected, ((n, s) for n, s in entries.values() if n not in folders), package.open)


def verify(target, receipt=None, reference=None):
    target = io_path(os.path.abspath(target), tree=True)
    if reference is not None:
        reference = io_path(os.path.abspath(reference), tree=True)
        print("正在比对指定存档。下列程序清单和发行编号来自参考文件，不能据此断定待查副本归属、授权或侵权。")
    info = regular(target, directory=True)
    if stat.S_ISDIR(info.st_mode):
        require(receipt is None, "整包收据只适用于安装包或 ZIP")
        expected = expected_files(reference or target / "release.origin")
        print("目录核验仅覆盖发行文件，跳过本机 workspace、models 和 runtime 数据目录。")
        return compare(expected, directory_entries(target, expected), lambda n: (target / n).open("rb"))
    require(info.st_size <= MAX_SIZE, "待核验文件过大")
    if receipt is not None:
        receipt = io_path(os.path.abspath(receipt), tree=True)
    with target.open("rb") as stream:
        header = stream.read(2)
        stream.seek(0)
        if header == b"MZ" or header != b"PK" and target.suffix.lower() == ".exe":
            require(reference is None, "安装包请使用 --receipt 提供发行收据")
            receipt = receipt or target.with_name("artifacts.origin")
            return check_receipt(stream, receipt, ".exe")[1]
        if not receipt:
            print("仅核对 ZIP 内的程序文件。如需核对 ZIP 整包，请加 --receipt 指定发行收据。")
        doc, match = check_receipt(stream, receipt, ".zip") if receipt else (None, True)
        return check_zip(stream, doc, reference) and match


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="便携版 ZIP、解压的程序目录、已安装版本槽或 Setup.exe")
    parser.add_argument("--receipt", type=Path, help="发行收据 artifacts.origin，安装包默认使用同目录收据")
    parser.add_argument("--reference", type=Path, help="指定存档 release.origin 及其同目录签名作参照，可核对标记被删除的 ZIP 或程序目录")
    args = parser.parse_args(argv)
    try:
        if verify(args.target, args.receipt, args.reference):
            print("核验通过")
            return 0
        print("与签名记录存在差异，请核对来源。")
        return 1
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError,
            struct.error, zlib.error, EOFError, OverflowError) as error:
        print(f"无法验证　{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
