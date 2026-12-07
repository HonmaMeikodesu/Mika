# Codex 回复后自动交给 Mika

手机上的 Mika 可以继续通过 ChatGPT 远程聊天向 Codex 发请求。带任务标记的回合结束时，云电脑上的 [codex_to_mika.py](../companions/mika/scripts/codex_to_mika.py) 会调用随仓库提供的 Mika CLI，把回复作为一个新任务交给手机。脚本运行在执行 Codex 回合的电脑上，使用 Python 3.10 或更新版本。

## 连好手机

先按 [Mika 远程连接说明](dev/remote-mcp.md) 部署并配对 Relay，或使用电脑可达的 [Mika 私网地址](cli.md#连接手机)。手机端需要支持 `task_recovery`，以便在任务记录的保留期内对同一个 Codex 回合去重。

在云电脑上拉取本仓库。从仓库根目录运行下面的连接检查。把 URL 换成可达的 Mika 地址，把手机「连接电脑」的访问令牌保存在仓库外的私有文件里。

```bash
python3 companions/mika/scripts/mika_cli.py --url https://mika.example.com \
  --token-file /path/to/mika.token doctor --json
```

如果希望所有回复进入同一个 Mika 测试会话，可以用相同参数运行一次 `task run --goal "建立 Codex 验收会话，只回复已就绪" --json`，保存返回的 `conversation` 值。已有远程验收会话时，可使用之前的任务返回值。

## 配置 Codex

在云电脑上编辑 Codex 的 `~/.codex/config.toml`，把 `notify` 放在第一个配置表之前。使用实际的绝对路径、Mika 地址和会话 ID。配置 `--conversation` 可以在指定会话里启动下一轮，省略时每次投递会新建一个远程会话。设置 `--log-file` 才能在后台回调后检查投递日志，日志路径的父目录须已存在。

```toml
notify = [
  "/path/to/python3",
  "/path/to/Mika/companions/mika/scripts/codex_to_mika.py",
  "--url", "https://mika.example.com",
  "--token-file", "/path/to/mika.token",
  "--conversation", "mcp-11111111-1111-4111-8111-111111111111",
  "--log-file", "/path/to/codex-to-mika.log",
]
```

Windows 上可用 `C:/.../python.exe` 和对应的文件路径。已有 `notify` 时，通过同一个入口分别调用现有程序和此脚本，将 Codex 追加的同一份 JSON 传给两者。保存后重新启动桌面应用，使配置生效。[Codex `notify` 文档](https://learn.chatgpt.com/docs/config-file/config-advanced#notifications)

## 从手机验证一次

在手机上打开连到该云电脑的 ChatGPT 远程聊天。将下面的内容作为一条消息发给 Codex。脚本只检查本次通知里最后一条输入的首行。标记格式为 `MIKA_JOB_ID=` 加 1 到 64 个字母、数字、下划线或短横线。

```text
MIKA_JOB_ID=notify-test
请只回复「回执测试，请 Mika 确认收到」。
```

成功时，日志会出现 `Mika accepted task` 和任务编号，手机上的远程测试会话会出现这一轮。再发一条没有标记的普通消息，手机应当只有刚才那项任务。实际验收时，在 Codex 的最终回复里写明测试 App、构建版本、操作步骤和预期结果，Mika 会按其中明确的复测安排继续。

日志只记录投递状态和任务编号。回复加上任务说明最多 4000 个 UTF-16 码元，超长时会记录错误，可让 Codex 给一份更短的复测说明。出现 `Delivery is unconfirmed` 时，用日志中的编号运行 `mika task status TASK_ID` 查询原任务。脚本会先查询一次丢失回执的任务，同一个 Codex 回合再送达时仍使用同一个任务编号。[任务状态与回执恢复](cli.md#任务命令)

如果发了带标记的测试消息仍没有日志，先确认 Codex 已加载 `notify`，再核对使用的 Python 和脚本路径。需要在实际的桌面版本上验证从手机发起的回合也会触发 `notify`。
