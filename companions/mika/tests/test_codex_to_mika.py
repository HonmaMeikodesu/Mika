"""Exercise Codex notifications through the bundled CLI and a local fake phone."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid

from test_mika_cli import DISCOVERY, SKILL, TOKEN, api


SCRIPT = SKILL / "scripts/codex_to_mika.py"
CONVERSATION = "mcp-11111111-1111-4111-8111-111111111111"
DISCOVERY_WITH_RECOVERY = {**DISCOVERY, "capabilities": ["tasks", "task_recovery"]}


class CodexNotifyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.token_file = Path(directory.name) / "mika.token"
        self.token_file.write_text(TOKEN, encoding="utf-8")
        self.log_file = Path(directory.name) / "receipts.log"

    def notify(self, phone, **fields):
        notification = {
            "type": "agent-turn-complete",
            "thread-id": "thread-1",
            "turn-id": "turn-1",
            "input-messages": ["MIKA_JOB_ID=login-check\nPRIVATE INPUT"],
            "last-assistant-message": "修好了。\n\n请复测登录。🧪",
            **fields,
        }
        return subprocess.run([
            sys.executable, str(SCRIPT), "--url", f"http://127.0.0.1:{phone.server_port}",
            "--token-file", str(self.token_file), "--conversation", CONVERSATION,
            "--log-file", str(self.log_file), json.dumps(notification),
        ], capture_output=True, encoding="utf-8", timeout=10)

    def test_only_latest_user_message_can_opt_in(self):
        with api() as phone:
            skipped = [
                {"input-messages": ["MIKA_JOB_ID=old", "Ordinary follow-up"]},
                {"input-messages": ["Example marker below\nMIKA_JOB_ID=example"]},
                {"type": "approval-requested"},
            ]
            for fields in skipped:
                with self.subTest(fields=fields):
                    self.assertEqual(0, self.notify(phone, **fields).returncode)
            self.assertEqual([], phone.calls)

    def test_delivery_preserves_reply_and_reuses_task_id_on_replay(self):
        def respond(method, path, body):
            if path == "/api/v1":
                return 200, DISCOVERY_WITH_RECOVERY, {}
            return 201, {"task_id": body["request_id"], "conversation": CONVERSATION, "status": "queued"}, {}

        reply = "    修好了。\n\n请复测登录。🧪"
        with api(respond) as phone:
            for _ in range(2):
                self.assertEqual(0, self.notify(phone, **{"last-assistant-message": reply}).returncode)
            writes = [body for method, _, body in phone.calls if method == "POST"]
        self.assertEqual(2, len(writes))
        self.assertEqual(writes[0], writes[1])
        task_id = writes[0]["request_id"]
        self.assertEqual(task_id, str(uuid.UUID(task_id)))
        self.assertEqual(CONVERSATION, writes[0]["conversation"])
        self.assertTrue(writes[0]["goal"].endswith("\n\n" + reply))
        self.assertNotIn("PRIVATE INPUT", writes[0]["goal"])
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn(task_id, log)
        for private_text in (TOKEN, "PRIVATE INPUT", "请复测登录"):
            self.assertNotIn(private_text, log)

    def test_lost_receipt_checks_task_status_without_submitting_again(self):
        for accepted in (True, False):
            with self.subTest(accepted=accepted):
                task_id = None

                def respond(method, path, body):
                    nonlocal task_id
                    if path == "/api/v1":
                        return 200, DISCOVERY_WITH_RECOVERY, {}
                    if method == "POST":
                        task_id = body["request_id"]
                        return "drop"
                    if accepted:
                        return 200, {"task_id": task_id, "status": "done"}, {}
                    return 404, {"error": {"code": "not_found", "message": "Unknown task"}}, {}

                with api(respond) as phone:
                    result = self.notify(phone)
                    self.assertEqual(0 if accepted else 4, result.returncode)
                    self.assertEqual(1, sum(method == "POST" for method, _, _ in phone.calls))
                    self.assertIn(("GET", f"/api/v1/tasks/{task_id}", None), phone.calls)

    def test_oversized_reply_never_reaches_phone(self):
        with api() as phone:
            result = self.notify(phone, **{"last-assistant-message": "🧪" * 2000})
            self.assertEqual(2, result.returncode)
            self.assertEqual([], phone.calls)
        self.assertIn("goal limit of 4000 UTF-16 code units", self.log_file.read_text(encoding="utf-8"))
