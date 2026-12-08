"""Use Mika's authenticated MCP endpoint from a Codex stdio server."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

import mika_cli


def rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def read_reply(response, request_id):
    body = response.read(mika_cli.MAX_RESPONSE + 1)
    if len(body) > mika_cli.MAX_RESPONSE or response.headers.get_content_type() != "application/json":
        raise ValueError("Invalid MCP response")
    result = json.loads(body)
    if (not isinstance(result, dict) or result.get("jsonrpc") != "2.0"
            or result.get("id") != request_id or ("result" in result) == ("error" in result)):
        raise ValueError("Invalid JSON-RPC response")
    return result


def call_mika(client, request):
    request_id = request["id"]
    headers = {
        "Authorization": "Bearer " + client.token,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    params = request.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    version = meta.get("io.modelcontextprotocol/protocolVersion") if isinstance(meta, dict) else None
    if isinstance(version, str):
        headers["MCP-Protocol-Version"] = version
        method = request["method"]
        headers["Mcp-Method"] = method
        if method == "tools/call" and isinstance(params.get("name"), str):
            headers["Mcp-Name"] = urllib.parse.quote(params["name"], safe="")
    http_request = urllib.request.Request(
        client.base.removesuffix(mika_cli.API) + "/mcp",
        data=json.dumps(request, ensure_ascii=True).encode("utf-8"),
        method="POST",
        headers=headers,
    )
    try:
        with client.open(http_request) as response:
            return read_reply(response, request_id)
    except urllib.error.HTTPError as error:
        with error:
            try:
                reply = read_reply(error, request_id)
                if "error" in reply:
                    return reply
            except (OSError, http.client.HTTPException, ValueError):
                pass
        return rpc_error(request_id, -32000, f"Mika MCP returned HTTP {error.code}. Check the phone connection and access token.")
    except (OSError, http.client.HTTPException, ValueError):
        return rpc_error(request_id, -32000, "Could not read a valid reply from Mika MCP. Check the Relay and phone connection.")


def serve(client, input_stream, output_stream):
    output_lock = threading.Lock()

    def handle(line):
        try:
            message = json.loads(line)
        except ValueError:
            result = rpc_error(None, -32700, "Invalid JSON")
        else:
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                result = rpc_error(None, -32600, "Invalid JSON-RPC message")
            elif "id" not in message:
                # Mika's HTTP MCP endpoint is stateless and acknowledges notifications without a result.
                return
            elif not isinstance(message.get("method"), str):
                result = rpc_error(message["id"], -32600, "Missing JSON-RPC method")
            else:
                result = call_mika(client, message)
        with output_lock:
            output_stream.write(json.dumps(mika_cli.redact(result, [client.token])).encode("utf-8") + b"\n")
            output_stream.flush()

    with ThreadPoolExecutor(max_workers=4) as workers:
        for line in input_stream:
            if line.strip():
                workers.submit(handle, line)


def add_connection_flags(parser):
    parser.add_argument("--url", help="Mika Relay or private HTTP(S) origin")
    parser.add_argument("--token-file", type=Path, help="Private file containing the phone access token")
    parser.add_argument("--host-header", help="Public Relay hostname for a loopback HTTP connection")


def existing_notify(parser):
    try:
        import tomllib
    except ImportError:
        parser.error("Reading the existing Codex notify configuration requires Python 3.11. Pass --url and --token-file explicitly.")
    config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser() / "config.toml"
    if config.is_file():
        command = tomllib.loads(config.read_text(encoding="utf-8")).get("notify")
    else:
        command = None
    if isinstance(command, list) and len(command) >= 2 and all(isinstance(arg, str) for arg in command):
        if Path(command[1]).name == "codex_to_mika.py":
            return command[2:]
        if command[1:3] == ["codex", "notify"]:
            return command[3:]
        if Path(command[1]).name == "mika_cli.py" and command[2:4] == ["codex", "notify"]:
            return command[4:]
    parser.error("No Mika notify connection was found. Pass --url and --token-file.")


def load_connection(args, parser):
    if args.action == "setup" and not any((args.url, args.token_file, args.host_header)):
        options = argparse.ArgumentParser(prog=parser.prog, add_help=False)
        add_connection_flags(options)
        saved, _ = options.parse_known_args(existing_notify(parser))
        args.url, args.token_file, args.host_header = saved.url, saved.token_file, saved.host_header
    if not args.url or not args.token_file:
        parser.error("--url and --token-file are required")
    args.token_file = args.token_file.expanduser().resolve()
    args.device = None
    args.request_timeout = 65


def install_codex(client, args):
    discovered = call_mika(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    if "error" in discovered:
        raise ValueError(discovered["error"]["message"])
    result = discovered["result"]
    tools = result.get("tools") if isinstance(result, dict) else None
    if not isinstance(tools, list) or not any(isinstance(tool, dict) and tool.get("name") == "mika_run_task" for tool in tools):
        raise ValueError("The connected Mika does not expose the remote task tools.")

    skill = Path(__file__).with_name("SKILL.md").read_bytes()
    target = Path.home() / ".agents/skills/mika-codex/SKILL.md"
    if target.exists() and target.read_bytes() != skill:
        raise ValueError(f"A different skill already exists at {target}.")

    runner = [sys.executable, str(Path(mika_cli.__file__).resolve()), "codex", "serve",
              "--url", args.url, "--token-file", str(args.token_file)]
    if args.host_header is not None:
        runner.extend(("--host-header", args.host_header))
    try:
        listed = subprocess.run(["codex", "mcp", "list", "--json"], capture_output=True, text=True, check=True)
    except FileNotFoundError as error:
        raise ValueError("Install Codex CLI or put codex on PATH before running setup.") from error
    servers = json.loads(listed.stdout)
    if not isinstance(servers, list):
        raise ValueError("Codex did not return an MCP server list.")
    existing = next((server for server in servers if server.get("name") == args.server_name), None)
    if existing is None:
        subprocess.run(["codex", "mcp", "add", args.server_name, "--", *runner], check=True)
    else:
        transport = existing["transport"]
        if transport.get("command") != runner[0] or transport.get("args") != runner[1:]:
            raise ValueError(f"Codex already has an MCP server named {args.server_name}. Choose another --server-name.")
        if existing.get("enabled") is False:
            raise ValueError(f"Enable the {args.server_name} server in Codex settings.")

    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
            pending = Path(file.name)
            file.write(skill)
        try:
            os.link(pending, target)
        finally:
            pending.unlink(missing_ok=True)
    print(f"Mika MCP is ready as {args.server_name}. Open a new Codex session to load the tools and skill.")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["notify"]:
        from codex_to_mika import main as notify_main
        return notify_main(argv[1:])

    parser = argparse.ArgumentParser(prog="mika codex")
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("setup", help="Validate Mika and add its MCP server and skill to Codex")
    add_connection_flags(setup)
    setup.add_argument("--server-name", default="mika", help="Codex MCP server name")
    add_connection_flags(commands.add_parser("serve", help="Start Mika's stdio MCP server"))
    commands.add_parser("notify", help="Return explicitly tagged Codex replies to Mika")
    args = parser.parse_args(argv)
    secrets = []
    try:
        load_connection(args, parser)
        with mika_cli.connection(args, secrets) as (client, _):
            if args.action == "serve":
                serve(client, sys.stdin.buffer, sys.stdout.buffer)
            else:
                install_codex(client, args)
    except (mika_cli.CliError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(mika_cli.redact(str(error), secrets), file=sys.stderr)
        return 1
    return 0
