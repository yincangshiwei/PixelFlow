"""PixelFlow 工作流操作表、参数与本机 HTTP 调用。"""
import http.client
import json
import re
import socket
from contextlib import suppress

VERSION = "1.0.0"
IDENTITY = {"name": "pixelflow", "version": VERSION}
MAX_BYTES = 4 * 1024 * 1024
PREFIX = "pixelflow_"


def tool(description, properties=None, required=(), *, read_only=True, destructive=False):
    return {"description": description,
            "inputSchema": {"type": "object", "properties": properties or {},
                            "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": read_only, "destructiveHint": destructive,
                            "openWorldHint": False}}


NAME = {"type": "string", "minLength": 1, "maxLength": 240}
TEXT = {"type": "string", "minLength": 1}
STRINGS = {"type": "array", "items": TEXT}
FLOW = {"type": "object", "description": "完整 PixelFlow v2 工作流，结构参考 capabilities.example。",
        "properties": {"version": {"type": "integer", "enum": [2]}, "name": NAME,
                       "nodes": {"type": "array", "items": {"type": "object"}},
                       "edges": {"type": "array", "items": {"type": "object"}}},
        "required": ["version", "name", "nodes", "edges"], "additionalProperties": False}

# 三种入口使用相同的动作名。仅公开工作流操作，参数与授权的最终判断留在桌面端。
ACTIONS = {
    "capabilities": tool("查询 PixelFlow 工作流节点、参数及完整示例。编排前先查询。",
                         {"skill_version": {"type": "string", "minLength": 1, "maxLength": 64,
                                            "description": "可选，当前使用的 PixelFlow Skill 版本。"}}),
    "list_templates": tool("列出本机用户和官方工作流模板及分组。"),
    "get_template": tool("按名称和 official 读取模板。若清单中有目录提示，按顺序传实际绝对目录到 folders。",
                         {"name": NAME, "official": {"type": "boolean"}, "folders": STRINGS}, ["name"]),
    "save_template": tool("保存用户工作流模板。group 指定分组，需要替换同名模板时先征得用户同意。",
                          {"name": NAME, "flow": FLOW, "group": {"type": "string", "maxLength": 60},
                           "description": {"type": "string", "maxLength": 1000},
                           "overwrite": {"type": "boolean", "default": False}},
                          ["name", "flow"], read_only=False, destructive=True),
    "plan_workflow": tool("预检输入、节点及输出清单。仅 source 节点使用 inputs，路径用绝对路径。"
                          "保留 plan_id，10 分钟内单次有效，最多保留最近 4 份计划。",
                          {"flow": FLOW, "inputs": {**STRINGS, "minItems": 1}, "output_dir": TEXT},
                          ["flow", "output_dir"], read_only=False),
    "run_workflow": tool("提交已核对的非覆盖计划，等待桌面确认。返回 run_id 后查询 job_status。",
                         {"plan_id": TEXT}, ["plan_id"], read_only=False),
    "job_status": tool("查询本次工作流状态、失败原因及实际提交的成品。", {"run_id": TEXT}, ["run_id"]),
    "cancel_workflow": tool("请求停止本次工作流。已提交的成品保留，继续查询至结束。",
                            {"run_id": TEXT}, ["run_id"], read_only=False, destructive=True),
}


class AgentError(Exception):
    """可安全显示给 Agent 的错误，禁止携带本机认证信息。"""


class Cancellation:
    """撤销仍在等待桌面确认的调用，断开连接让宿主在执行前复核。"""
    def __init__(self):
        self.cancelled = False
        self.sock = None

    def attach(self, sock):
        self.sock = sock
        if self.cancelled:
            raise AgentError("请求已取消")

    def cancel(self):
        self.cancelled = True
        if self.sock:
            with suppress(OSError):
                self.sock.shutdown(socket.SHUT_RDWR)


def encode(value):
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, RecursionError):
        raise AgentError("JSON 含无效字符、数值或嵌套过深") from None


def decode(raw):
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise AgentError("JSON 不能包含重复字段")
        return fields

    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        encode(value)  # 拒绝非有限数字与无效代理字符，避免向下游传入不可编码的数据。
        return value
    except (ValueError, RecursionError):
        raise AgentError("需要有效的 UTF-8 JSON") from None


def read_config(path):
    if not path or not path.is_absolute():
        raise AgentError("请用 --config 指定 PixelFlow 设置提供的配置文件绝对路径")
    try:
        with path.open("rb") as stream:
            raw = stream.read(8193)
            if len(raw) > 8192:
                raise AgentError("连接配置过大")
            data = decode(raw)
    except OSError:
        raise AgentError("未找到连接配置。请启动 PixelFlow 并在设置中启用 Agent 接入") from None
    if (not isinstance(data, dict) or type(data.get("port")) is not int or not 1 <= data["port"] <= 65535
            or not isinstance(data.get("version"), str) or not re.fullmatch(r"\d+\.\d+\.\d+", data["version"])
            or not isinstance(data.get("token"), str) or not re.fullmatch(r"[-A-Za-z0-9._~+/=]{1,512}", data["token"])):
        raise AgentError("连接配置无效，请在 PixelFlow 设置中重新启用 Agent 接入")
    return data


def validate(value, schema, field="参数"):
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict):
            raise AgentError(f"{field} 必须是对象")
        if "properties" in schema:
            for key in schema["required"]:
                if key not in value:
                    raise AgentError(f"{field} 缺少 {key}")
            for key, item in value.items():
                if key not in schema["properties"]:
                    raise AgentError(f"{field} 含未声明字段 {key}")
                validate(item, schema["properties"][key], f"{field}.{key}")
    elif kind == "array":
        if not isinstance(value, list) or len(value) < schema.get("minItems", 0):
            raise AgentError(f"{field} 需要有效数组")
        for item in value:
            validate(item, schema["items"], field)
    elif kind == "string":
        if (not isinstance(value, str) or len(value) > schema.get("maxLength", MAX_BYTES)
                or len(value.strip()) < schema.get("minLength", 0)):
            raise AgentError(f"{field} 文本类型或长度无效")
    elif kind == "integer":
        if type(value) is not int or value not in schema["enum"]:
            raise AgentError("仅支持 v2 工作流")
    elif kind == "boolean" and type(value) is not bool:
        raise AgentError(f"{field} 需要布尔值")


def call(config, action, arguments, cancellation=None):
    return call_with_skill_version(config, action, arguments, cancellation)[0]


def call_with_skill_version(config, action, arguments, cancellation=None):
    """使用本次连接对应的 Skill 版本，避免桌面重启后混用两份连接配置。"""
    if action not in ACTIONS:
        raise AgentError("未知的 PixelFlow 工作流操作")
    validate(arguments, ACTIONS[action]["inputSchema"])
    body = encode(arguments)
    if len(body) > MAX_BYTES:
        raise AgentError("请求超过 4 MiB，请缩小范围")
    # 每次重新读取，允许桌面重启、重置凭据或关闭接入。固定环回地址，不跟随代理或重定向。
    data = read_config(config)
    if data["version"] != VERSION:
        raise AgentError("接入版本与 PixelFlow 不一致，请从桌面设置重新获取安装指令")
    connection = http.client.HTTPConnection("127.0.0.1", data["port"], timeout=180)
    try:
        if cancellation is not None:
            connection.connect()
            cancellation.attach(connection.sock)
        connection.request("POST", "/v1/" + action, body,
                           {"Authorization": "Bearer " + data["token"], "Content-Type": "application/json"})
        response = connection.getresponse()
        if 300 <= response.status < 400:
            raise AgentError("拒绝跟随服务重定向")
        raw = response.read(MAX_BYTES * 2 + 1)
        if len(raw) > MAX_BYTES * 2:
            raise AgentError("响应过大，请缩小工作流范围")
        reply = decode(raw)
        if isinstance(reply, dict):
            if reply.get("ok") is False and isinstance(reply.get("error"), str):
                raise AgentError(reply["error"].replace(data["token"], "***"))
            if 200 <= response.status < 300 and reply.get("ok") is True and "result" in reply:
                return reply["result"], data.get("skill_version")
        raise AgentError("PixelFlow 返回了无效响应")
    except (OSError, http.client.HTTPException):
        raise AgentError("未收到 PixelFlow 应答。请检查桌面接入状态和任务记录，避免重复提交") from None
    finally:
        connection.close()
