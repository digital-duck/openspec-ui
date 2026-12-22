"""Typed events and the turn-result protocol (design D2).

Events describe what the agent *said and did*. They are not its reasoning.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class EventKind(str, Enum):
    MESSAGE = "message"
    TOOL_CALL = "tool_call"
    FILE_EDIT = "file_edit"
    QUESTION = "question"
    ERROR = "error"
    REFUSED = "refused"
    FINISHED = "finished"


@dataclass(frozen=True)
class AgentEvent:
    kind: EventKind
    data: dict[str, Any] = field(default_factory=dict)


# Every agent turn must end with a structured result of this shape.
# "needs_answer" is how the agent asks the human instead of guessing.
TURN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "status": {"enum": ["done", "needs_answer"]},
        "question": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["status"],
}

TURN_SYSTEM_PROMPT = (
    "You work under human review. If a decision is ambiguous or has real trade-offs, "
    "do not guess: finish your turn with status 'needs_answer', a clear 'question', and "
    "'options' when there are discrete choices. Otherwise finish with status 'done'."
)

FILE_EDIT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
# Claude Code delivers the structured turn result through this pseudo-tool.
_STRUCTURED_TOOL = "StructuredOutput"
