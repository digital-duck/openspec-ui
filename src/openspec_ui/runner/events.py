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


FILE_EDIT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
