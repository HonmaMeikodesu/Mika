---
name: mika-codex
description: Send a message or delegate a phone task to Mika, continue a Mika conversation, or handle a tagged request from Mika in Codex. Use when the user asks Codex and their Android Mika agent to work together.
---

# Work with Mika

- Use the configured Mika MCP tools. To send a quoted message, pass the message itself as `goal` to `mika_run_task`. Use the user's requested goal and constraints for delegated work.
- For a follow-up in a remote Mika chat, pass its `conversation` from the previous task or `mika_list_tasks`. Each new turn returns its own `task_id`. Keep both values. Use the requested chat when the user names one.
- Use `mika_wait_task` with a bounded wait and inspect the returned status. Report receipt once a task ID is returned, and report completion from the task result. Use `mika_answer` for a question only when you have the answer. Ask the user to take over on the phone when Mika requests it.
- When the tool exposes `request_id`, generate a UUID before submitting. If the reply is lost, query that ID with `mika_task_status` before considering a retry.
- When Mika sends a Codex request whose first line is `MIKA_JOB_ID=<id>`, finish the requested work and put the outcome in your final reply. If the reply needs a phone retest, include the app, steps and expected result. The configured notification can return the reply to Mika. Keep it short enough to fit in a Mika task and avoid sending a second copy through MCP.
- If the Mika tools are missing, tell the user to run `mika codex setup` on the computer that runs Codex and open a new session. Keep credentials in the configured token file.
