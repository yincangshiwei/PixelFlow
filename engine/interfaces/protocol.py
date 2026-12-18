"""请求结构由 contracts/requests.json 定义。业务参数在功能入口继续校验。"""
import json
from pathlib import Path

SPEC = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "requests.json")
                  .read_text(encoding="utf-8"))
VERSION = SPEC["protocol_version"]
MAX_BYTES = SPEC["max_bytes"]


def encode(message: dict, *, canonical=False) -> bytes:
    data = json.dumps(message, ensure_ascii=False, allow_nan=False,
                      sort_keys=canonical, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("响应超过协议长度上限，请分批请求")
    return data + b"\n"


def _object(pairs):
    fields = dict(pairs)
    if len(pairs) != len(fields):
        raise ValueError("JSON 含重复字段")
    return fields


def _invalid_float(value):
    raise ValueError(f"不允许非有限数 {value}")


def decode(line: bytes) -> dict:
    message = json.loads(line.decode("utf-8"), object_pairs_hook=_object,
                         parse_constant=_invalid_float)
    if not isinstance(message, dict):
        raise ValueError("请求必须为对象")
    return message


def _valid_string(value):
    return (isinstance(value, str) and bool(value.strip()) and "\0" not in value
            and value.isprintable() and len(value) <= 32767)


def request_id(message):
    key = message.get("request_id")
    if not _valid_string(key) or len(key) > 128:
        raise ValueError("request_id 必须是 1–128 个可显示字符")
    return key


def validate(message):
    if set(message) != {"protocol_version", "request_id", "method", "params"}:
        raise ValueError("请求字段与契约不匹配")
    version = message["protocol_version"]
    if type(version) is not int or version != VERSION:
        raise ValueError(f"不支持该协议版本，当前版本为 {VERSION}")
    method = message["method"]
    if not isinstance(method, str) or method not in SPEC["methods"]:
        raise ValueError("未知的请求方法")
    params = message["params"]
    _fields(params, SPEC["methods"][method])
    return method, params


def _fields(values, schema):
    if not isinstance(values, dict):
        raise ValueError("参数必须为对象")
    if values.keys() - {k.rstrip("?") for k in schema}:
        raise ValueError("请求含未声明的参数")
    for field, kind in schema.items():
        name = field.rstrip("?")
        if name not in values and field.endswith("?"):
            continue
        value = values.get(name)
        if isinstance(kind, list):
            ok = value in kind
        elif kind == "string":
            ok = _valid_string(value)
        elif kind == "string[]":
            ok = isinstance(value, list) and bool(value) and all(map(_valid_string, value))
        elif kind == "object":
            ok = isinstance(value, dict)
        elif kind == "boolean":
            ok = type(value) is bool
        elif kind == "nonnegative":
            ok = type(value) is int and value >= 0
        elif kind == "version":
            ok = type(value) is int and value == 1
        else:
            _fields(value, SPEC["types"][kind])
            continue
        if not ok:
            raise ValueError(f"参数 {name} 缺失、类型错误或取值不支持")
