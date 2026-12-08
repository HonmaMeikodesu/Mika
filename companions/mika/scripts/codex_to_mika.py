#!/usr/bin/env python3
"""Forward explicitly tagged Codex replies to Mika's task API."""

import argparse
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
import uuid


MIKA_CLI = Path(__file__).resolve().with_name("mika_cli.py")
JOB_MARKER = re.compile(r"MIKA_JOB_ID=([A-Za-z0-9_-]{1,64})")
MAX_GOAL = 4_000  # RemoteTaskService.MAX_GOAL, measured in UTF-16 code units.


def marked_job(notification):
    if notification.get("type") != "agent-turn-complete":
        return None
    messages = notification.get("input-messages")
    if not isinstance(messages, list) or not messages or not isinstance(messages[-1], str):
        return None
    first_line = messages[-1].partition("\n")[0].strip()
    match = JOB_MARKER.fullmatch(first_line)
    return match.group(1) if match else None


def mika_task(args, *action, goal=None):
    command = [
        sys.executable, str(MIKA_CLI),
        "--url", args.url, "--token-file", args.token_file, "--json",
    ]
    if args.host_header is not None:
        command.extend(("--host-header", args.host_header))
    command.extend(("task", *action))
    try:
        result = subprocess.run(command, input=goal, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return 2, {}
    try:
        value = json.loads(result.stdout)
    except ValueError:
        value = None
    return result.returncode, value if isinstance(value, dict) else {}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Mika Task API origin or /api/v1 URL")
    parser.add_argument("--host-header", help="Public Relay hostname for a loopback HTTP connection")
    parser.add_argument("--token-file", required=True, help="Private file containing the phone's access token")
    parser.add_argument("--conversation", help="Reuse a remote conversation ID returned by Mika")
    parser.add_argument("--log-file", type=Path, help="Append delivery receipts to this file")
    parser.add_argument("notification", help="JSON argument appended by Codex notify")
    args = parser.parse_args(argv)

    log_options = {"level": logging.INFO, "format": "%(asctime)s %(levelname)s %(message)s"}
    try:
        logging.basicConfig(filename=args.log_file, encoding="utf-8", **log_options)
    except OSError:
        logging.basicConfig(**log_options)
        logging.warning("Could not open the receipt log. Using stderr.")

    try:
        notification = json.loads(args.notification)
    except ValueError:
        notification = None
    if not isinstance(notification, dict):
        logging.error("Expected a Codex notification JSON object.")
        return 2
    job_id = marked_job(notification)
    if job_id is None:
        return 0

    thread_id = notification.get("thread-id")
    turn_id = notification.get("turn-id")
    if not all(isinstance(value, str) and value for value in (thread_id, turn_id)):
        logging.error("The marked notification has no Codex thread or turn ID.")
        return 2
    task_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "mika-codex-notify/" + json.dumps([thread_id, turn_id])))
    reply = notification.get("last-assistant-message")
    if not isinstance(reply, str) or not reply.strip():
        logging.error("No reply text to forward for Mika task %s.", task_id)
        return 2
    goal = (f"这是 Codex 对任务 {job_id} 的回复。"
            "如有明确的真机复测安排，请执行并记录结果。其他情况下，简要确认收到。\n\n"
            + reply.rstrip())
    try:
        payload = goal.encode("utf-8")
    except UnicodeError:
        logging.error("Invalid reply text for Mika task %s.", task_id)
        return 2
    if len(goal.encode("utf-16-le")) // 2 > MAX_GOAL:
        logging.error("Reply and task header exceed Mika's goal limit of %d UTF-16 code units for task %s.",
                      MAX_GOAL, task_id)
        return 2

    submit = ["run", "--request-id", task_id, "--goal-file", "-"]
    if args.conversation:
        submit.extend(("--conversation", args.conversation))
    logging.info("Submitting Mika task %s.", task_id)
    code, receipt = mika_task(args, *submit, goal=payload)
    if receipt.get("task_id") == task_id:
        logging.info("Mika accepted task %s.", task_id)
        return 0
    if code <= 0 or code in (4, 130):
        _, status = mika_task(args, "status", task_id)
        if status.get("task_id") == task_id:
            logging.info("Mika confirmed task %s after a missing receipt.", task_id)
            return 0
        logging.error("Delivery is unconfirmed for Mika task %s. Query that task ID before retrying.", task_id)
        return 4

    error = receipt.get("error")
    http_status = error.get("http_status") if isinstance(error, dict) else None
    if type(http_status) is int:
        logging.error("Mika refused task %s (HTTP %d).", task_id, http_status)
    else:
        logging.error("Mika CLI could not submit task %s (exit %d).", task_id, code)
    return code


if __name__ == "__main__":
    sys.exit(main())
