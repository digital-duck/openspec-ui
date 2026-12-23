"""Stand-ins for Claude Code: a `claude` command and a `claude_agent_sdk` module that play the same script.

The script is a list of steps: {"say": text}, {"model": name} (what later messages report),  {"tool": name, "input": {...}} (asked about unless "allowed"), {"env": NAME},
{"hang": true}. The result carries usage unless "no_usage" is among them. A tool that is allowed is noted in `ran`.
"""
import asyncio
import json
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path

USAGE = {"input_tokens": 11, "output_tokens": 7, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 5}

CLAUDE = r'''#!{python}
import json, os, subprocess, sys, time
base = {base!r}
argv = sys.argv[1:]
prompt = sys.stdin.read()
steps = json.load(open(base + "/script.json"))
json.dump({"argv": argv, "prompt": prompt, "cwd": os.getcwd()}, open(base + "/call.json", "w"))
config = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]["openspec_ui"]
session = argv[argv.index("--resume") + 1] if "--resume" in argv else "s-1"
def out(obj): print(json.dumps({**obj, "session_id": session}), flush=True)
server = subprocess.Popen([config["command"], *config["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def rpc(i, method, params):
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n"); server.stdin.flush()
    return json.loads(server.stdout.readline())["result"]
rpc(1, "initialize", {"protocolVersion": "2025-06-18"})
assert rpc(2, "tools/list", {})["tools"][0]["name"] == "ask"
out({"type": "system", "subtype": "init"})
denials, n, model = [], 2, {}
for step in steps:
    if "model" in step:
        model = {"model": step["model"]}
    elif "say" in step:
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": step["say"]}], **model}})
    elif "env" in step:
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": step["env"] + "=" + os.environ.get(step["env"], "")}]}})
    elif "hang" in step:
        subprocess.run(["sleep", "60"])
    elif "tool" in step:
        out({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": step["tool"], "input": step["input"]}]}})
        allowed, inp = step.get("allowed", False), step["input"]
        if not allowed:
            n += 1
            got = json.loads(rpc(n, "tools/call", {"name": "ask", "arguments": {"tool_name": step["tool"], "input": inp}})["content"][0]["text"])
            allowed, inp = got["behavior"] == "allow", got.get("updatedInput", inp)
        if allowed:
            open(base + "/ran", "a").write(json.dumps([step["tool"], inp]) + "\n")
        else:
            denials.append({"tool_name": step["tool"], "tool_input": step["input"]})
result = {"type": "result", "subtype": "success", "is_error": False, "duration_ms": 42, "permission_denials": denials}
if {"no_usage": True} not in steps:
    result["usage"] = {usage!r}
out(result)
server.stdin.close(); server.wait()
'''


def write_script(base: Path, steps: list) -> None:
    (base / "script.json").write_text(json.dumps(steps))


def claude_command(base: Path) -> str:
    path = base / "claude-stub"
    path.write_text(CLAUDE.replace("{python}", sys.executable).replace("{base!r}", repr(str(base))).replace("{usage!r}", repr(USAGE)))
    path.chmod(0o755)
    return str(path)


def sdk_module(base: Path) -> types.ModuleType:
    """The parts of `claude_agent_sdk` the runner uses."""
    sdk = types.ModuleType("claude_agent_sdk")

    @dataclass
    class TextBlock:
        text: str

    @dataclass
    class ToolUseBlock:
        name: str
        input: dict

    @dataclass
    class AssistantMessage:
        content: list
        model: str | None = None

    @dataclass
    class ResultMessage:
        session_id: str
        permission_denials: list
        usage: dict | None
        subtype: str = "success"
        is_error: bool = False
        duration_ms: int = 42
        result: str = ""

    @dataclass
    class PermissionResultAllow:
        updated_input: dict | None = None

    @dataclass
    class PermissionResultDeny:
        message: str = ""

    class ClaudeAgentOptions(types.SimpleNamespace):
        pass

    class ClaudeSDKClient:
        def __init__(self, options):
            self.options, self.stopped = options, asyncio.Event()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def query(self, prompt):
            sdk.calls.append({"prompt": prompt, "options": self.options})

        async def interrupt(self):
            self.stopped.set()

        async def receive_response(self):
            import os

            steps = json.loads((base / "script.json").read_text())
            session = self.options.resume or "s-1"
            denials, model = [], None
            for step in steps:
                if self.stopped.is_set():
                    break
                if "model" in step:
                    model = step["model"]
                elif "say" in step:
                    yield AssistantMessage([TextBlock(step["say"])], model)
                elif "env" in step:
                    yield AssistantMessage([TextBlock(step["env"] + "=" + os.environ.get(step["env"], ""))])
                elif "hang" in step:
                    await self.stopped.wait()
                elif "tool" in step:
                    yield AssistantMessage([ToolUseBlock(step["tool"], step["input"])])
                    allowed, inp = step.get("allowed", False), step["input"]
                    if not allowed:
                        got = await self.options.can_use_tool(step["tool"], inp, None)
                        allowed = isinstance(got, PermissionResultAllow)
                        inp = got.updated_input if allowed else inp
                    if allowed:
                        with (base / "ran").open("a") as f:
                            f.write(json.dumps([step["tool"], inp]) + "\n")
                    else:
                        denials.append({"tool_name": step["tool"], "tool_input": step["input"]})
            yield ResultMessage(session, denials, None if {"no_usage": True} in steps else USAGE)

    for cls in (TextBlock, ToolUseBlock, AssistantMessage, ResultMessage, PermissionResultAllow, PermissionResultDeny,
                ClaudeAgentOptions, ClaudeSDKClient):
        setattr(sdk, cls.__name__, cls)
    sdk.calls = []
    return sdk
