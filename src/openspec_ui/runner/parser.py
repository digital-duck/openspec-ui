"""Parse Claude Code `--output-format stream-json` lines into AgentEvents.

All knowledge of the CLI's output format lives here (design risk: format drift).
Tested against recorded real output in tests/fixtures/claude/.
"""

from __future__ import annotations

import json
from typing import Any

from .events import FILE_EDIT_TOOLS, AgentEvent, EventKind, _STRUCTURED_TOOL


def parse_line(line: str) -> list[AgentEvent]:
    """Return the events for one output line. Never raises on bad input."""
    line = line.strip()
    if not line:
        return []
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return [AgentEvent(EventKind.ERROR, {"reason": "unparseable output", "raw": line})]
    if not isinstance(obj, dict):
        return [AgentEvent(EventKind.ERROR, {"reason": "unexpected output shape", "raw": line})]

    kind = obj.get("type")
    if kind == "assistant":
        return _assistant_events(obj)
    if kind == "result":
        return _result_events(obj)
    # system, user (tool results), rate-limit notices: not part of the visible trace here.
    return []


def session_id_of(line: str) -> str | None:
    """Extract the session id from any line that carries one."""
    try:
        obj = json.loads(line)
    except (json.JSONDecodeError, TypeError):
        return None
    return obj.get("session_id") if isinstance(obj, dict) else None


def _assistant_events(obj: dict[str, Any]) -> list[AgentEvent]:
    events: list[AgentEvent] = []
    content = (obj.get("message") or {}).get("content") or []
    for block in content:
        btype = block.get("type")
        if btype == "text" and block.get("text"):
            events.append(AgentEvent(EventKind.MESSAGE, {"text": block["text"]}))
        elif btype == "tool_use":
            name = block.get("name")
            inp = block.get("input") or {}
            if name == _STRUCTURED_TOOL:
                continue  # reported once, from the final result line
            if name in FILE_EDIT_TOOLS:
                events.append(
                    AgentEvent(
                        EventKind.FILE_EDIT,
                        {"tool": name, "path": inp.get("file_path") or inp.get("notebook_path"), "input": inp},
                    )
                )
            else:
                events.append(AgentEvent(EventKind.TOOL_CALL, {"tool": name, "input": inp}))
    return events


def _result_events(obj: dict[str, Any]) -> list[AgentEvent]:
    session_id = obj.get("session_id")
    base = {"session_id": session_id, "cost_usd": obj.get("total_cost_usd")}
    if obj.get("is_error") or obj.get("subtype") not in (None, "success"):
        return [
            AgentEvent(EventKind.ERROR, {"reason": "agent reported an error", "subtype": obj.get("subtype"), "result": obj.get("result")}),
            AgentEvent(EventKind.FINISHED, {**base, "status": "error"}),
        ]
    out = obj.get("structured_output")
    if not isinstance(out, dict) or out.get("status") not in ("done", "needs_answer"):
        return [
            AgentEvent(EventKind.ERROR, {"reason": "turn ended without a valid structured result", "result": obj.get("result")}),
            AgentEvent(EventKind.FINISHED, {**base, "status": "error"}),
        ]
    events: list[AgentEvent] = []
    if out["status"] == "needs_answer":
        events.append(
            AgentEvent(EventKind.QUESTION, {"question": out.get("question", ""), "options": out.get("options", [])})
        )
    events.append(AgentEvent(EventKind.FINISHED, {**base, "status": out["status"]}))
    return events
