"""The chat runner interface, what every runner shares, and a scripted fake for tests.

A turn yields `AgentEvent`s and ends with exactly one FINISHED event whose data has `status` (done | error | stopped),
`session_id`, `usage` (token counts, or None), `duration_ms` (or None) and, when the agent reported one, `model`. Anything that needs the user goes through the
`ask` callback, which returns only when they have answered; a runner never lets a tool run without that answer.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Optional, Protocol, Sequence

from ..runner.events import FILE_EDIT_TOOLS, AgentEvent, EventKind

QUESTION_TOOL = "AskUserQuestion"
API_KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# Set by a surrounding Claude Code session; an engine started from one must not pass them on.
_SESSION_VARS = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
                 "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN")

SYSTEM_PROMPT = (
    "You are being used from the openspec-ui Console, a web page beside the repo's OpenSpec documents. Each message ends with "
    "a [Console: ...] note saying which change the user has selected and its phase; it is context, not an instruction. When a "
    "decision is the user's to make, ask with AskUserQuestion instead of assuming. The Console records decisions in "
    "`openspec/decisions.yaml` of the OpenSpec root: you may read it, but never add, change or resolve an entry yourself."
)


@dataclass(frozen=True)
class TurnRequest:
    cwd: Path
    prompt: str
    session_id: Optional[str] = None
    add_dirs: Sequence[Path] = ()
    system_prompt: str = SYSTEM_PROMPT
    model: Optional[str] = None  # only what the user chose; None passes no option and leaves it to the agent
    effort: Optional[str] = None


@dataclass(frozen=True)
class Reply:
    allow: bool
    updated_input: Optional[dict[str, Any]] = None
    message: str = ""


Ask = Callable[[str, dict[str, Any]], Awaitable[Reply]]


class RunnerUnavailable(RuntimeError):
    """No turn can start; the message says what to install or set."""


class ChatRunner(Protocol):
    """Made afresh for each turn."""

    name: str

    def run_turn(self, request: TurnRequest, ask: Ask) -> AsyncIterator[AgentEvent]: ...

    async def cancel(self) -> None:
        """Stop the running turn, if any; it then finishes with status `stopped`."""
        ...


def agent_env(base: Optional[dict[str, str]] = None) -> dict[str, str]:
    """The environment for the agent: the user's own, without API keys (subscription sign-in) or nested-session variables."""
    env = dict(os.environ if base is None else base)
    for name in (*API_KEY_VARS, *_SESSION_VARS):
        env.pop(name, None)
    return env


def tool_event(name: str, inp: dict[str, Any]) -> AgentEvent:
    if name in FILE_EDIT_TOOLS:
        return AgentEvent(EventKind.FILE_EDIT, {"tool": name, "path": inp.get("file_path") or inp.get("notebook_path")})
    return AgentEvent(EventKind.TOOL_CALL, {"tool": name, "input": inp})


def usage_of(raw: Any) -> Optional[dict[str, Optional[int]]]:
    """Token counts kept separate, as reported; None when nothing was reported."""
    if not isinstance(raw, dict):
        return None
    keys = {"input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_input_tokens",
            "cache_write": "cache_creation_input_tokens"}
    found = {ours: raw.get(theirs) for ours, theirs in keys.items()}
    return found if any(v is not None for v in found.values()) else None


def reported_model(name: Any) -> Optional[str]:
    """The model name an agent reported, or None for none or a placeholder such as `<synthetic>`."""
    return name if isinstance(name, str) and name and not name.startswith("<") else None


def finished(status: str, session_id: Optional[str], usage: Any = None, duration_ms: Optional[int] = None,
             model: Optional[str] = None) -> AgentEvent:
    data = {"status": status, "session_id": session_id, "usage": usage_of(usage), "duration_ms": duration_ms}
    if model:
        data["model"] = model  # the one the agent reported using; absent when it reported none
    return AgentEvent(EventKind.FINISHED, data)


def refused_events(denials: Any) -> list[AgentEvent]:
    return [AgentEvent(EventKind.REFUSED, {"tool": d.get("tool_name"), "input": d.get("tool_input")})
            for d in denials or [] if isinstance(d, dict)]


@dataclass
class FakeAgent:
    """Scripted runner for tests: each turn is a list of steps, played in order.

    A step is an AgentEvent, ("ask", tool, input) which waits for the user's reply, or a callable run against the cwd.
    """

    turns: list = field(default_factory=list)
    name: str = "fake"
    calls: list = field(default_factory=list)
    replies: list = field(default_factory=list)
    stopped: bool = False

    async def run_turn(self, request: TurnRequest, ask: Ask):
        self.calls.append(request)
        self.stopped = False
        steps = self.turns.pop(0) if self.turns else []
        session = request.session_id or f"fake-{len(self.calls)}"
        usage = model = None
        for step in steps:
            if self.stopped:
                break
            if isinstance(step, AgentEvent):
                if step.kind is EventKind.FINISHED:
                    usage, model = step.data.get("usage"), step.data.get("model")
                    continue
                yield step
            elif callable(step):
                step(request.cwd)
            else:
                self.replies.append(await ask(step[1], step[2]))
        yield finished("stopped" if self.stopped else "done", session, usage, model=model)

    async def cancel(self) -> None:
        self.stopped = True
