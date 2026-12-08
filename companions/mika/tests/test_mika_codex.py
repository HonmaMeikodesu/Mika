"""Exercise the installed Codex entry points with a simulated Mika endpoint."""

from contextlib import redirect_stdout
from importlib.util import find_spec
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_mika_cli import SCRIPT, TOKEN, api


sys.path.insert(0, str(SCRIPT.parent))
import mika_cli
import mika_codex


TASK = {"name": "mika_run_task", "inputSchema": {"type": "object"}}


def rpc(method, request_id, params=None):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


def phone_reply(method, path, request):
    assert (method, path) == ("POST", "/mcp")
    result = {
        "initialize": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                       "serverInfo": {"name": "Mika", "version": "test"}},
        "tools/list": {"tools": [TASK]},
        "tools/call": {"structuredContent": {"task_id": "new-task", **request.get("params", {}).get("arguments", {})}},
    }[request["method"]]
    return 200, {"jsonrpc": "2.0", "id": request["id"], "result": result}, {}


class CodexIntegrationTest(unittest.TestCase):
    def test_stdio_sends_exact_goal_to_the_existing_remote_conversation(self):
        goal = "你好吗mika"
        conversation = "mcp-11111111-1111-4111-8111-111111111111"
        initialize = rpc("initialize", 1)
        notice = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        request = rpc("tools/call", 2, {"name": "mika_run_task", "arguments": {
            "goal": goal, "conversation": conversation,
        }})
        with tempfile.TemporaryDirectory() as folder, api(phone_reply) as phone:
            token_file = Path(folder) / "mika.token"
            token_file.write_text(TOKEN, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "codex", "serve", "--url",
                 f"http://127.0.0.1:{phone.server_port}", "--token-file", str(token_file)],
                input="".join(json.dumps(message) + "\n" for message in (initialize, notice, request)),
                encoding="utf-8", capture_output=True, check=True, timeout=10,
            )
        replies = {row["id"]: row["result"] for row in map(json.loads, result.stdout.splitlines())}
        self.assertEqual({1, 2}, set(replies))
        self.assertEqual("Mika", replies[1]["serverInfo"]["name"])
        self.assertEqual({"task_id": "new-task", "goal": goal, "conversation": conversation},
                         replies[2]["structuredContent"])
        self.assertEqual({"initialize", "tools/call"}, {body["method"] for _, _, body in phone.calls})
        self.assertNotIn(TOKEN, result.stdout)

    @unittest.skipUnless(find_spec("tomllib"), "Automatic notify import needs Python 3.11")
    def test_setup_reuses_notify_and_is_idempotent(self):
        commands = []
        servers = []

        def codex(command, **_options):
            commands.append(command)
            if command[2] == "list":
                return subprocess.CompletedProcess(command, 0, stdout=json.dumps(servers))
            servers.append({"name": command[3], "enabled": True,
                            "transport": {"command": command[5], "args": command[6:]}})
            return subprocess.CompletedProcess(command, 0)

        with tempfile.TemporaryDirectory() as folder, api(phone_reply) as phone:
            home = Path(folder)
            token_file = home / "mika.token"
            token_file.write_text(TOKEN, encoding="utf-8")
            notify = [sys.executable, "/old/codex_to_mika.py", "--url", f"http://127.0.0.1:{phone.server_port}",
                      "--host-header", "mika.example.com", "--token-file", str(token_file)]
            config = home / ".codex/config.toml"
            config.parent.mkdir()
            original = "notify = " + json.dumps(notify)
            config.write_text(original, encoding="utf-8")
            with (patch.object(Path, "home", return_value=home),
                  patch.object(mika_codex.os, "environ", {}),
                  patch.object(mika_codex.subprocess, "run", side_effect=codex),
                  redirect_stdout(io.StringIO())):
                self.assertEqual(0, mika_codex.main(["setup"]))
                self.assertEqual(0, mika_codex.main(["setup"]))
            self.assertEqual(original, config.read_text(encoding="utf-8"))
            self.assertTrue((home / ".agents/skills/mika-codex/SKILL.md").is_file())
        self.assertEqual(1, sum(command[2] == "add" for command in commands))
        self.assertIn("mika.example.com", servers[0]["transport"]["args"])
        self.assertNotIn(TOKEN, str(commands))

    def test_modern_mcp_passes_required_http_headers(self):
        with api(phone_reply) as phone:
            client = mika_cli.Client(f"http://127.0.0.1:{phone.server_port}/api/v1", TOKEN,
                                     host_header="mika.example.com")
            with patch.object(client.opener, "open", wraps=client.opener.open) as wrapped:
                response = mika_codex.call_mika(client, rpc("tools/call", 3, {
                    "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                    "name": "mika_run_task", "arguments": {"goal": "hello"},
                }))
        self.assertIn("result", response)
        request = wrapped.call_args.args[0]
        self.assertEqual("2026-07-28", request.get_header("Mcp-protocol-version"))
        self.assertEqual("tools/call", request.get_header("Mcp-method"))
        self.assertEqual("mika_run_task", request.get_header("Mcp-name"))
        self.assertEqual("mika.example.com", request.get_header("Host"))


if __name__ == "__main__":
    unittest.main()
