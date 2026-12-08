# Codex 与 Mika

在云电脑里让 Codex 发消息、交任务和读取手机上的结果。在手机 Mika 里，用对应技能通过已连接的 Codex 远程会话发起请求。

## 云电脑上的 Codex

先安装 Codex CLI，再按[安装方式](computer-install.md#cli安装)安装 Mika CLI。已有本地 wheel 和 Python 3.11 时，可以用 uv 离线安装到独立工具环境。

```bash
uv tool install --offline --no-index --python 3.11 /path/to/mika_phone_cli-0.1.1-py3-none-any.whl
```

在手机的「设置 → 高级 → 连接电脑」完成[远程 Relay 配对](dev/remote-mcp.md)或[私网连接](cli.md#连接手机)，把手机的访问令牌保存在私有文件里。

```bash
mika codex setup --url https://mika.example.com --token-file /path/to/mika.token
```

当 Codex 和 Relay 在同一台机器上，使用 Relay 的本机监听地址和公开域名。

```bash
mika codex setup --url http://127.0.0.1:18787 \
  --host-header mika.example.com --token-file /path/to/mika.token
```

已经配置 Mika 的 `notify` 时，用 Python 3.11 或更新版本执行 `mika codex setup` 即可沿用其中的连接参数。显式传连接参数时支持 Python 3.10。安装会先用令牌检查手机上的 MCP 工具，再注册 `mika` 服务器并安装 `mika-codex` 技能。打开新的 Codex 会话，用 `/mcp` 查看工具。 [Codex MCP 配置](https://learn.chatgpt.com/docs/extend/mcp)

可以直接对 Codex 说「用 Mika 工具发原文‘你好吗mika’，等它回复」。发送用 `mika_run_task`。同一轮用 `task_id` 查状态和结果，在已有远程聊天里继续时将以前返回的 `conversation` 传给 `mika_run_task`。 [Mika 工具](mcp.md#工具)

## 手机 Mika 发请求

启用内置技能「与云电脑 Codex 协作」。旧版 Mika 可以在「设置 → 记忆与技能 → 导入技能」导入这份 [SKILL.md](../core/src/main/resources/skills/codex-handoff/SKILL.md)，再确认收下。手机上需有能访问该云电脑的 Codex 远程会话。

发给 Codex 的消息可用下面的格式。技能会在正确的会话里交接请求，并用编号对应返回的内容。

```text
MIKA_JOB_ID=phone-test
请检查当前构建是否通过，并回复状态。
```

## 将带标记的回复自动送回手机

已有 Mika `notify` 配置时可以沿用。也可用打包后的 `mika codex notify`。把下面的顶层配置放在 Codex `config.toml` 的第一个配置表之前。安装路径、Mika URL 和令牌文件按实际值填写。

```toml
notify = [
  "/path/to/mika", "codex", "notify",
  "--url", "https://mika.example.com",
  "--token-file", "/path/to/mika.token",
  "--log-file", "/path/to/codex-to-mika.log",
]
```

同机 Relay 也可使用 `--url http://127.0.0.1:18787` 加 `--host-header mika.example.com`。如果希望回到固定的远程会话，在命令里加 `--conversation mcp-…`，值取自之前的任务回执。配置多个通知程序时，由同一个入口将 Codex 追加的 JSON 分发给各程序。 [Codex 通知配置](https://learn.chatgpt.com/docs/config-file/config-advanced#notifications)

重新打开 Codex 后，从手机远程会话发一条带标记的消息。回合结束后，日志中的 `Mika accepted task` 和任务编号表示手机已接收，手机上会出现对应的任务。标记只识别最后一条用户输入的首行，ID 允许 1–64 个字母、数字、下划线或短横线。

回传需要手机支持 `task_recovery`，回复连同任务说明最多 4000 个 UTF-16 码元。回执丢失时先用日志中的任务编号查询现有任务。支持该功能的手机会在记录保留期内按 Codex 回合去重。 [任务状态与回执恢复](cli.md#任务命令)
