"""Agent 入口黑盒检查。只连接测试进程的环回服务，不读取真实桌面配置。"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

from engine import agent, agent_api as api, agent_skill

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "engine" / "agent.py"
METHODS = {"capabilities", "list_templates", "get_template", "save_template", "plan_workflow",
           "run_workflow", "job_status", "cancel_workflow"}
TOKEN = "test-only-fake-credential"
MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
          "io.modelcontextprotocol/clientCapabilities": {}}
NO_SKILL = {"skill_version": "1.1.0", "skill_check": {"status": "missing", "installed": []}}


def rpc(key, method, **params):
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if key is not None:
        message["id"] = key
    return api.encode(message) + b"\n"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers.get("Authorization"), payload))
        if self.server.reply is None:
            self.server.waiting.set()
            self.connection.settimeout(5)
            if not self.connection.recv(1):
                self.server.closed.set()
            return
        status, value = self.server.reply
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/v1/run_workflow")
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(api.encode(value))

    def log_message(self, *_):
        pass


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name).resolve() / "本机 连接.json"
        self.home = self.config.parent / "独立用户"
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home), "CODEX_HOME": "", "CLAUDE_CONFIG_DIR": ""
        }))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.reply = (200, {"ok": True, "result": {"version": "1.0.0", "name": "图片"}})
        self.server.calls = []
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.configure()

    def configure(self, **params):
        data = {"port": self.server.server_port, "token": TOKEN, "version": "1.0.0", **params}
        self.config.write_bytes(api.encode(data))

    def install(self, base, version):
        path = base / "skills" / "pixelflow" / "SKILL.md"
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(f'\ufeff---\r\nname: pixelflow\r\nmetadata:\r\n  version: "{version}"\r\n---\r\n{TOKEN}'.encode())
        return path

    def invoke(self, *args, stdin=b"", code=0, module=False, configured=True):
        command = ["-m", "engine", "--agent"] if module else [str(SCRIPT)]
        if configured:
            command.extend(["--config", str(self.config)])
        env = {**os.environ, "HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}
        result = subprocess.run([sys.executable, "-B", *command, *args], cwd=ROOT if module else self.config.parent,
                                env=env, input=stdin, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertNotIn(TOKEN.encode(), result.stdout + result.stderr)
        return result.stdout

    def test_offline_info_and_skill(self):
        self.assertEqual(json.loads(self.invoke("info", configured=False)),
                         {"name": "pixelflow", "version": "1.0.0", "service_version": None, "compatible": None,
                          **NO_SKILL})
        self.configure(version="1.1.0")
        info = json.loads(self.invoke("info", module=True))
        self.assertEqual(info["service_version"], "1.1.0")
        self.assertFalse(info["compatible"])
        self.assertFalse(json.loads(self.invoke("call", "capabilities", code=1))["ok"])
        self.config.unlink()
        self.assertIsNone(json.loads(self.invoke("info"))["compatible"])
        self.assertFalse(json.loads(self.invoke("call", "capabilities", code=1))["ok"])
        for configured in (True, False):
            skill = self.invoke("skill", configured=configured).decode("utf-8")
            self.assertTrue(skill.startswith("---\nname: pixelflow\ndescription: "))
            self.assertIn(info["version"], skill)
            self.assertIn('  version: "1.1.0"', skill)
            if configured:
                argv = json.loads(skill.split("```json\n", 1)[1].split("\n```", 1)[0])
                self.assertEqual(argv, [sys.executable, str(SCRIPT), "--config", str(self.config)])
        with patch.object(sys, "frozen", True, create=True):
            self.assertIn('"--agent"', agent.skill(self.config))
        self.assertFalse(self.server.calls)

    def test_cli_direct_stdin_and_module(self):
        self.assertEqual(json.loads(self.invoke("call", "capabilities")),
                         {"ok": True, "result": {**self.server.reply[1]["result"], **NO_SKILL}})
        self.invoke("call", "get_template", "--json", '{"name":"相册"}')
        self.invoke("call", "get_template", "--json", "-", module=True,
                    stdin=api.encode({"name": "商品", "official": True, "folders": ["电商"]}))
        self.assertEqual(self.server.calls, [
            ("/v1/capabilities", "Bearer " + TOKEN, {}),
            ("/v1/get_template", "Bearer " + TOKEN, {"name": "相册"}),
            ("/v1/get_template", "Bearer " + TOKEN, {"name": "商品", "official": True, "folders": ["电商"]}),
        ])

    def test_skill_checks_are_local_read_only_and_per_client(self):
        old = self.install(self.home / ".codex", "1.0.0")
        self.install(self.home / ".claude", "1.10.0")
        self.install(self.home / ".agents", "1.1.0")
        original = old.read_bytes()
        raw = self.invoke("info")
        self.assertNotIn(self.home.name.encode(), raw)
        report = json.loads(raw)["skill_check"]
        self.assertEqual(report["status"], "outdated")
        self.assertEqual(report["installed"], [
            {"client": "codex", "version": "1.0.0", "status": "outdated"},
            {"client": "claude", "version": "1.10.0", "status": "newer"},
            {"client": "agents", "version": "1.1.0", "status": "current"},
        ])
        self.assertIn("请勿降级", report["message"])
        self.assertEqual(json.loads(self.invoke("call", "list_templates"))["skill_check"], report)
        self.assertEqual(old.read_bytes(), original)
        self.assertEqual(self.server.calls, [("/v1/list_templates", "Bearer " + TOKEN, {})])

        os.environ["CODEX_HOME"] = str(self.home / "代码")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / "助手")
        self.install(self.home / "代码", "1.1.0")
        self.install(self.home / "助手", "1.1.0")
        current = json.loads(self.invoke("info"))["skill_check"]
        self.assertEqual(current["status"], "current")
        self.assertEqual(len(current["installed"]), 3)
        self.assertNotIn("message", current)
        self.configure(skill_version="1.2.0")
        self.assertEqual(json.loads(self.invoke("info"))["skill_check"]["status"], "outdated")
        self.configure(skill_version=TOKEN)
        self.assertEqual(json.loads(self.invoke("info"))["skill_version"], "1.1.0")

    def test_custom_skill_and_mcp_initialization(self):
        path = self.install(self.home / "私人目录", "1.0.0")
        self.install(self.home / ".codex", "1.1.0")
        args = ["--skill-file", str(path)]
        self.assertIn("绝对路径", json.loads(self.invoke("--skill-file", "SKILL.md", "info", code=1))["error"])
        skill = self.invoke(*args, "skill").decode()
        self.assertEqual(json.loads(skill.split("```json\n")[1].split("\n```")[0])[-2:], args)
        report = json.loads(self.invoke(*args, "info"))["skill_check"]
        self.assertEqual(report["installed"], [{"client": "custom", "version": "1.0.0", "status": "outdated"}])
        self.assertIn("1.1.0", report["message"])
        self.server.reply = (200, {"ok": True, "result": {"skill_version": "1.1.0", "skill_status": "outdated"}})
        command = ["call", "capabilities", "--json", '{"skill_version":"1.0.0"}']
        result = json.loads(self.invoke(*args, *command))["result"]
        self.assertEqual(result["skill_check"], report)
        self.assertEqual(result["skill_status"], "outdated")
        self.assertEqual(self.server.calls[-1][-1], {"skill_version": "1.0.0"})
        lines = rpc(1, "initialize", protocolVersion="2025-11-25") + rpc(2, "server/discover", _meta=MODERN)
        lines += rpc(3, "tools/call", name="pixelflow_capabilities", _meta=MODERN)
        raw = self.invoke(*args, "mcp", stdin=lines)
        self.assertNotIn("私人目录".encode(), raw)
        results = {r["id"]: r["result"] for r in map(json.loads, raw.splitlines())}
        self.assertEqual(results[1]["instructions"], report["message"])
        self.assertEqual(results[2]["instructions"], report["message"])
        self.assertEqual(results[2]["cacheScope"], "private")
        self.assertEqual(results[3]["structuredContent"], result)
        path.write_text(skill, encoding="utf-8")
        current = json.loads(self.invoke(*args, "info"))["skill_check"]
        self.assertEqual(current["status"], "current")
        self.assertNotIn("message", current)

    def test_mcp_without_discovery_reports_updates_once_and_rechecks(self):
        path = self.install(self.home / ".codex", "1.0.0")
        sent = Event()

        class Sink(io.BytesIO):
            def flush(self):
                sent.set()

        class Stream:
            def readline(self, _):
                return next(sequence, b"")

        def messages():
            for key in (1, 2):
                yield rpc(key, "tools/call", name="pixelflow_list_templates", _meta=MODERN)
                self.assertTrue(sent.wait(3))
                sent.clear()
            self.configure(skill_version="1.3.0")
            yield rpc(3, "tools/call", name="pixelflow_list_templates", _meta=MODERN)

        sink = Sink()
        sequence = messages()
        agent.serve(Stream(), sink, self.config, path)
        results = {r["id"]: r["result"] for r in map(json.loads, sink.getvalue().splitlines())}
        self.assertIn("1.1.0", results[1]["content"][1]["text"])
        self.assertEqual(len(results[2]["content"]), 1)
        self.assertIn("1.3.0", results[3]["content"][1]["text"])
        self.assertTrue(all(r["structuredContent"] == self.server.reply[1]["result"] for r in results.values()))

    def test_limited_skill_header_and_unknown_version(self):
        path = self.install(self.home / ".codex", TOKEN)
        report = json.loads(self.invoke("info"))["skill_check"]
        self.assertEqual(report["status"], "unknown")
        self.assertIn("未知", report["message"])
        self.assertIsNone(report["installed"][0]["version"])
        for header in ("metadata:\n  version: '1.1.0'\n  version: 1.2.0", "  version: 1.1.0",
                       "metadata:\n  other:\n    version: 1.1.0", "metadata:\n  version: 1.1.0\n" + "x" * 8200):
            path.write_text(f"---\nname: pixelflow\n{header}\n---\nmetadata:\n  version: 1.1.0", encoding="utf-8")
            self.assertEqual(agent_skill.check(path)["skill_check"]["status"], "unknown")
        stream = io.BytesIO(b"---\nname: pixelflow\nmetadata:\n  version: '1.1.0'\n---\n\xff")
        self.assertEqual(agent_skill.read_version(stream), "1.1.0")
        self.assertEqual(stream.read(), b"\xff")

    def test_skill_command_only_uses_aliases_pointing_to_this_process(self):
        directory = self.config.parent
        self.configure(command="untrusted", args=["--invalid"])
        python = directory / "python" / "Scripts" / "python.exe"
        source = directory / "source" / "agent.py"
        engine = directory / "engine" / "pixelflow-engine.exe"
        for path in (python, source, engine):
            path.parent.mkdir(parents=True)
            path.touch()
        # 两条等价的绝对路径，无需为测试申请系统符号链接权限。
        executable = directory / "engine" / ".." / "python" / "Scripts" / "python.exe"
        script = directory / "python" / ".." / "source" / "agent.py"
        with patch.object(sys, "executable", str(executable)), patch.object(agent, "__file__", str(script)):
            self.assertEqual(agent.launch_command(self.config)[:2], [str(python), str(source)])
            with patch.object(sys, "frozen", True, create=True):
                self.assertEqual(agent.launch_command(self.config)[:2], [str(executable), "--agent"])
                sys.executable = str(directory / "source" / ".." / "engine" / engine.name)
                self.assertEqual(agent.launch_command(self.config)[:2], [str(engine), "--agent"])

    def test_config_rotation_validation_and_redirect(self):
        self.configure(token="replaced-token", host="untrusted.invalid")
        api.call(self.config, "list_templates", {})
        self.assertEqual(self.server.calls[-1][1], "Bearer replaced-token")
        self.configure()
        self.server.reply = (302, {"ok": True, "result": {}})
        self.assertFalse(json.loads(self.invoke("call", "capabilities", code=1))["ok"])
        self.assertEqual(len(self.server.calls), 2)
        self.assertEqual(self.server.calls[-1][1], "Bearer " + TOKEN)
        for bad in ({"token": TOKEN + "\r\nfoo"}, {"port": True}, {"port": 65536}, {"version": 1}):
            self.configure(**bad)
            with self.assertRaises(api.AgentError):
                api.call(self.config, "capabilities", {})
        with self.assertRaises(api.AgentError):
            api.call(Path("relative.json"), "capabilities", {})
        self.assertEqual(len(self.server.calls), 2)

    def test_cli_invalid_arguments_have_no_side_effect(self):
        for raw in (b'[]', b'{}', b'{"run_id":"a","run_id":"b"}', b'{"run_id":1e999}',
                    b'{"run_id":"x","confirm":true}', b'{"run_id":"\\udf30"}'):
            failure = json.loads(self.invoke("call", "cancel_workflow", "--json", "-", stdin=raw, code=1))
            self.assertFalse(failure["ok"])
        for action, arguments in [
            ("../file.manage", {}), ("save_template", {"name": "A", "flow": {"version": 1}}),
            ("plan_workflow", {"flow": {}, "inputs": [], "output_dir": "D:/output"}),
            ("run_workflow", {"plan_id": "a", "confirm_overwrite": True}),
        ]:
            with self.assertRaises(api.AgentError):
                api.call(self.config, action, arguments)
        self.assertFalse(self.server.calls)

    def test_workflow_and_template_arguments(self):
        flow = json.loads((ROOT / "docs/examples/抠图留档与并行压缩.pixelflow.json").read_text(encoding="utf-8-sig"))
        name = flow["name"]
        request = {"name": name, "flow": flow, "group": "电商", "description": "留档并导出", "overwrite": False}
        self.invoke("call", "save_template", "--json", "-", stdin=api.encode(request))
        self.assertEqual(self.server.calls[-1], ("/v1/save_template", "Bearer " + TOKEN, request))
        plan = {"flow": flow, "output_dir": str(self.config.parent)}
        api.call(self.config, "plan_workflow", plan)
        self.assertEqual(self.server.calls[-1], ("/v1/plan_workflow", "Bearer " + TOKEN, plan))
        for changed in ({"group": "a" * 61}, {"description": "a" * 1001}, {"name": "a" * 241},
                        {"overwrite": 1}, {"flow": {**flow, "version": 1}}):
            with self.assertRaises(api.AgentError):
                api.call(self.config, "save_template", {**request, **changed})
        self.assertEqual(len(self.server.calls), 2)

    def test_initialize_tools_and_call(self):
        lines = rpc(0, "initialize", protocolVersion="2025-06-18", clientInfo={}, capabilities={})
        lines += rpc(None, "notifications/initialized") + rpc(1, "tools/list") + rpc("alive", "ping")
        lines += rpc(2, "tools/call", name="pixelflow_capabilities", arguments={})
        results = {r["id"]: r["result"] for r in map(json.loads, self.invoke("mcp", stdin=lines).splitlines())}
        self.assertEqual(results[0]["protocolVersion"], "2025-06-18")
        self.assertEqual(results[0]["serverInfo"]["version"], "1.0.0")
        self.assertNotIn("instructions", results[0])
        self.assertEqual(results["alive"], {})
        tools = results[1]["tools"]
        self.assertEqual({tool["name"] for tool in tools}, {"pixelflow_" + name for name in METHODS})
        self.assertTrue(all(t["inputSchema"]["additionalProperties"] is False for t in tools))
        self.assertFalse(results[2]["isError"])
        self.assertEqual(results[2]["structuredContent"], {**self.server.reply[1]["result"], **NO_SKILL})
        self.assertEqual(json.loads(results[2]["content"][0]["text"]), results[2]["structuredContent"])

    def test_modern_requests_and_protocol_errors(self):
        self.server.reply = (400, {"ok": False, "error": "计划已过期 " + TOKEN})
        lines = b'{broken\n' + rpc(1, "server/discover", _meta=MODERN)
        lines += rpc(2, "tools/list", _meta=MODERN)
        lines += rpc(3, "tools/call", _meta=MODERN, name="pixelflow_run_workflow", arguments={"plan_id": "old"})
        lines += rpc(4, "tools/call", _meta=MODERN, name="pixelflow_file.manage")
        lines += rpc(5, "tools/list", _meta={**MODERN, "io.modelcontextprotocol/protocolVersion": "2099-01-01"})
        lines += rpc(6, "tools/list") + rpc(7, "file.manage", _meta=MODERN)
        lines += rpc(8, "tools/call", _meta=MODERN, name="pixelflow_cancel_workflow", arguments={})
        lines += rpc(None, "tools/call", _meta=MODERN, name="pixelflow_capabilities")
        replies = {r["id"]: r for r in map(json.loads, self.invoke("mcp", stdin=lines, module=True).splitlines())}
        self.assertEqual(replies[None]["error"]["code"], -32700)
        self.assertIn("2026-07-28", replies[1]["result"]["supportedVersions"])
        self.assertEqual(replies[1]["result"]["_meta"]["io.modelcontextprotocol/serverInfo"], api.IDENTITY)
        self.assertEqual(replies[2]["result"]["resultType"], "complete")
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertIn("过期", replies[3]["result"]["content"][0]["text"])
        self.assertTrue(replies[8]["result"]["isError"])
        for key, code in [(4, -32602), (5, -32022), (6, -32602), (7, -32601)]:
            self.assertEqual(replies[key]["error"]["code"], code)
        self.assertEqual(self.server.calls, [("/v1/run_workflow", "Bearer " + TOKEN, {"plan_id": "old"})])

    def test_cancel_rpc_and_ping_during_desktop_confirmation(self):
        sink = io.BytesIO()
        self.server.reply = None
        self.server.waiting = Event()
        self.server.closed = Event()

        class Stream:
            def readline(self, _):
                return next(sequence, b"")

        def messages():
            yield rpc(1, "tools/call", _meta=MODERN, name="pixelflow_run_workflow", arguments={"plan_id": "test"})
            self.assertTrue(self.server.waiting.wait(3))
            yield rpc(2, "ping", _meta=MODERN)
            yield rpc(None, "notifications/cancelled", requestId=1)
            self.assertTrue(self.server.closed.wait(3))

        sequence = messages()
        agent.serve(Stream(), sink, self.config)
        self.assertEqual(json.loads(sink.getvalue())["id"], 2)
