"""The default runner: headless `claude -p` with stream-json output and our permission prompt tool."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

from ..runner.events import AgentEvent, EventKind
from .base import Ask, TurnRequest, agent_env, finished, refused_events, reported_model, tool_event

log = logging.getLogger(__name__)
_LINE_LIMIT = 32 * 1024 * 1024
_SERVER = Path(__file__).with_name("permission_server.py")
PROMPT_TOOL = "mcp__openspec_ui__ask"


def events_of(obj: dict[str, Any]) -> list[AgentEvent]:
    """The events in one stream-json object, the final `result` excepted."""
    if obj.get("type") != "assistant":
        return []
    out = []
    for block in (obj.get("message") or {}).get("content") or []:
        if block.get("type") == "text" and block.get("text"):
            out.append(AgentEvent(EventKind.MESSAGE, {"text": block["text"]}))
        elif block.get("type") == "tool_use":
            out.append(tool_event(block.get("name"), block.get("input") or {}))
    return out


class CliRunner:
    name = "cli"

    def __init__(self, binary: str = "claude", kill_grace: float = 3.0) -> None:
        self.binary, self.kill_grace = binary, kill_grace
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._stopped = False

    def command(self, request: TurnRequest, socket_path: str) -> list[str]:
        server = {"command": sys.executable, "args": ["-I", str(_SERVER), socket_path]}
        cmd = [self.binary, "-p", "--output-format", "stream-json", "--verbose",
               "--mcp-config", json.dumps({"mcpServers": {"openspec_ui": server}}),
               "--permission-prompt-tool", PROMPT_TOOL,
               "--append-system-prompt", request.system_prompt]
        for folder in request.add_dirs:
            cmd.append(f"--add-dir={folder}")
        if request.model:
            cmd += ["--model", request.model]
        if request.effort:
            cmd += ["--effort", request.effort]
        if request.session_id:
            cmd += ["--resume", request.session_id]
        return cmd  # the prompt goes on stdin, so no text of the user's is read as an option

    def environment(self) -> dict[str, str]:
        env = agent_env()
        # A request waits as long as the user takes: no idle cut-off, and no moving it to the background.
        env.setdefault("CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT", "0")
        env.setdefault("CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS", "0")
        return env

    async def run_turn(self, request: TurnRequest, ask: Ask):
        folder = tempfile.mkdtemp(prefix="osui-")  # private to this user
        path = os.path.join(folder, "ask.sock")
        waiting: set[asyncio.Task] = set()

        async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            waiting.add(asyncio.current_task())
            try:
                req = json.loads(await reader.readline())
                reply = await ask(req["tool_name"], req["input"])
                out = ({"behavior": "allow", "updatedInput": reply.updated_input or req["input"]} if reply.allow
                       else {"behavior": "deny", "message": reply.message or "the user denied this"})
                writer.write(json.dumps(out).encode() + b"\n")
                await writer.drain()
            except Exception:  # no answer is a denial: the helper reads the closed socket as one
                log.exception("a permission request was not answered")
            finally:
                writer.close()
                waiting.discard(asyncio.current_task())

        server = proc = stderr = None
        session, done, model = request.session_id, False, None
        try:
            server = await asyncio.start_unix_server(serve, path=path, limit=_LINE_LIMIT)
            try:
                proc = self._proc = await asyncio.create_subprocess_exec(
                    *self.command(request, path), cwd=str(request.cwd), env=self.environment(), limit=_LINE_LIMIT,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    start_new_session=True)  # its own process group, so Stop also ends what it started
            except (FileNotFoundError, NotADirectoryError, PermissionError) as e:
                yield AgentEvent(EventKind.ERROR, {"reason": f"cannot start {self.binary}: {e}"})
                yield finished("error", session)
                return
            stderr = asyncio.create_task(proc.stderr.read())
            if self._stopped:  # Stop came while it was starting
                await self.cancel()
            try:
                proc.stdin.write(request.prompt.encode())
                await proc.stdin.drain()
                proc.stdin.close()
            except OSError:
                pass  # it has already exited; the missing result is reported below
            async for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    kind = obj.get("type")
                except (ValueError, AttributeError):
                    yield AgentEvent(EventKind.ERROR, {"reason": "unparseable output", "raw": line[:2000]})
                    continue
                session = obj.get("session_id") or session
                if kind != "result":
                    model = reported_model(obj.get("model") or (obj.get("message") or {}).get("model")) or model
                    for ev in events_of(obj):
                        yield ev
                    continue
                done = True
                failed = obj.get("is_error") or obj.get("subtype") not in (None, "success")
                for ev in refused_events(obj.get("permission_denials")):
                    yield ev
                if failed and not self._stopped:
                    reason = obj.get("result") or "; ".join(obj.get("errors") or []) or obj.get("subtype")
                    yield AgentEvent(EventKind.ERROR, {"reason": str(reason)})
                status = "stopped" if self._stopped else "error" if failed else "done"
                yield finished(status, session, obj.get("usage"), obj.get("duration_ms"), model)
            code = await proc.wait()
            if not done:
                if not self._stopped:
                    detail = (await stderr).decode("utf-8", errors="replace").strip()[-2000:]
                    yield AgentEvent(EventKind.ERROR, {"reason": detail or f"the agent exited with code {code}"})
                yield finished("stopped" if self._stopped else "error", session, model=model)
        finally:
            if proc is not None and proc.returncode is None:
                self._signal(proc, signal.SIGKILL)
                await proc.wait()
            if stderr is not None:
                stderr.cancel()
            for task in list(waiting):
                task.cancel()
            if server is not None:
                server.close()
            shutil.rmtree(folder, ignore_errors=True)
            self._proc = None

    def _signal(self, proc, sig: int) -> None:
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    async def cancel(self) -> None:
        proc = self._proc
        self._stopped = True
        if proc is None or proc.returncode is not None:
            return
        self._signal(proc, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), self.kill_grace)
        except asyncio.TimeoutError:
            self._signal(proc, signal.SIGKILL)
