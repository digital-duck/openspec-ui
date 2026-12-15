"""Claude Code runner: headless `claude -p` with stream-json output."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import AsyncIterator, Optional, Sequence

from .events import TURN_SCHEMA, TURN_SYSTEM_PROMPT, AgentEvent, EventKind
from .parser import parse_line, session_id_of

# Long stream-json lines (init, large tool inputs) exceed asyncio's 64 KiB default.
_LINE_LIMIT = 32 * 1024 * 1024

# Conservative default: file work only. Commands (e.g. the repo's test runner,
# `openspec`) must be allowed explicitly per target repo via extra_allowed_tools.
DEFAULT_TOOLS = ("Read", "Write", "Edit", "Glob", "Grep")


class ClaudeCodeRunner:
    def __init__(
        self,
        *,
        binary: str = "claude",
        tools: Sequence[str] = DEFAULT_TOOLS,
        extra_allowed_tools: Sequence[str] = (),
        permission_mode: str = "acceptEdits",
        kill_grace_seconds: float = 3.0,
    ) -> None:
        self._binary = binary
        self._tools = list(tools)
        self._allowed = [*tools, *extra_allowed_tools]
        self._permission_mode = permission_mode
        self._kill_grace = kill_grace_seconds
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._cancelled = False

    def _available_tools(self) -> list[str]:
        # "Bash(openspec *)" makes the Bash tool available; the pattern limits its use.
        names = [t.split("(")[0] for t in self._allowed]
        return list(dict.fromkeys(names))

    def build_command(self, prompt: str, session_id: Optional[str]) -> list[str]:
        # Never bypass permissions; anything not allowed is denied (no prompts).
        cmd = [
            self._binary, "-p", prompt,
            "--output-format", "stream-json", "--verbose",
            "--json-schema", json.dumps(TURN_SCHEMA),
            "--append-system-prompt", TURN_SYSTEM_PROMPT,
            "--permission-mode", self._permission_mode,
            "--permission-prompts", "none",
            "--tools", ",".join(self._available_tools()),
            "--allowedTools", ",".join(self._allowed),
        ]
        if session_id:
            cmd += ["--resume", session_id]
        return cmd

    async def run_turn(
        self, workdir: Path, prompt: str, *, session_id: Optional[str] = None
    ) -> AsyncIterator[AgentEvent]:
        self._cancelled = False
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self.build_command(prompt, session_id),
                cwd=str(workdir),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=_LINE_LIMIT,
            )
        except FileNotFoundError:
            yield AgentEvent(EventKind.ERROR, {"reason": f"agent binary not found: {self._binary}"})
            yield AgentEvent(EventKind.FINISHED, {"status": "error", "session_id": session_id})
            return

        proc = self._proc
        stderr_task = asyncio.create_task(proc.stderr.read())
        seen_session = session_id
        finished = False
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace")
            seen_session = session_id_of(line) or seen_session
            for ev in parse_line(line):
                if ev.kind is EventKind.FINISHED:
                    finished = True
                yield ev
        code = await proc.wait()
        stderr = (await stderr_task).decode("utf-8", errors="replace").strip()
        self._proc = None

        if self._cancelled:
            yield AgentEvent(EventKind.FINISHED, {"status": "cancelled", "session_id": seen_session})
        elif not finished:
            yield AgentEvent(
                EventKind.ERROR,
                {"reason": f"agent exited with code {code} without a result", "stderr": stderr[-2000:]},
            )
            yield AgentEvent(EventKind.FINISHED, {"status": "error", "session_id": seen_session})

    async def cancel(self) -> None:
        proc = self._proc
        if proc is None or proc.returncode is not None:
            return
        self._cancelled = True
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), self._kill_grace)
        except asyncio.TimeoutError:
            proc.kill()
