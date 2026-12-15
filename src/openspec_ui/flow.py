"""The checkpoint flow: stages, gates, and what to do next.

`next_action` is a pure function of (OpenSpec status, recorded decisions). Because it
only reads durable facts, a restarted engine reconstructs the same pending gate
(spec: checkpoint-gates, "Gate state survives restart").
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence

from .openspec_cli import ChangeStatus


class Gate(str, Enum):
    PROPOSAL = "proposal"
    DESIGN = "design"
    TASKS = "tasks"
    BEFORE_APPLY = "before_apply"
    AFTER_TESTS = "after_tests"


class DecisionType(str, Enum):
    APPROVE = "approve"
    REQUEST_CHANGES = "request_changes"
    ANSWER = "answer"


@dataclass(frozen=True)
class Stage:
    name: str
    artifacts: tuple[str, ...]  # OpenSpec artifacts this stage produces ((), for non-planning)
    gate: Gate


# Order matters: a stage may only start once every earlier gate is approved.
STAGES: tuple[Stage, ...] = (
    Stage("proposal", ("proposal",), Gate.PROPOSAL),
    Stage("design", ("specs", "design"), Gate.DESIGN),
    Stage("tasks", ("tasks",), Gate.TASKS),
    Stage("before_apply", (), Gate.BEFORE_APPLY),  # pure checkpoint, no agent work
    Stage("apply", (), Gate.AFTER_TESTS),  # implement, run tests, then gate on evidence
)
STAGE_BY_NAME = {s.name: s for s in STAGES}


class ActionKind(str, Enum):
    RUN_STAGE = "run_stage"
    AWAIT_GATE = "await_gate"
    DONE = "done"


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    stage: Optional[Stage] = None
    feedback: Optional[str] = None  # human comment from a request-changes decision


@dataclass(frozen=True)
class DecisionFact:
    """The minimal fact the flow needs from a recorded decision (oldest first)."""

    gate: str
    type: str
    comment: Optional[str] = None
    # For request_changes: True once the engine has finished a revision turn after it
    # (derived from recorded events, so it survives restarts).
    revised: bool = False


def latest_for(gate: Gate, decisions: Sequence[DecisionFact]) -> Optional[DecisionFact]:
    """Latest approve / request_changes decision for a gate (answers don't count)."""
    for d in reversed(decisions):
        if d.gate == gate.value and d.type in (DecisionType.APPROVE.value, DecisionType.REQUEST_CHANGES.value):
            return d
    return None


def is_approved(gate: Gate, decisions: Sequence[DecisionFact]) -> bool:
    d = latest_for(gate, decisions)
    return d is not None and d.type == DecisionType.APPROVE.value


def blocking_gate(stage: Stage, decisions: Sequence[DecisionFact]) -> Optional[Gate]:
    """First earlier gate that is not approved, or None if `stage` may start."""
    for s in STAGES:
        if s is stage:
            return None
        if not is_approved(s.gate, decisions):
            return s.gate
    return None


def _stage_work_done(stage: Stage, status: ChangeStatus, apply_finished: bool) -> bool:
    if stage.name == "before_apply":
        return True
    if stage.name == "apply":
        return apply_finished
    return all(a in status.done() for a in stage.artifacts)


def next_action(status: ChangeStatus, decisions: Sequence[DecisionFact], apply_finished: bool = False) -> Action:
    """What the engine should do next.

    `apply_finished` is True once an apply turn and its test evidence exist.
    """
    for stage in STAGES:
        latest = latest_for(stage.gate, decisions)
        if latest is not None and latest.type == DecisionType.APPROVE.value:
            continue
        if latest is not None and latest.type == DecisionType.REQUEST_CHANGES.value:
            if latest.revised:
                return Action(ActionKind.AWAIT_GATE, stage)
            return Action(ActionKind.RUN_STAGE, stage, feedback=latest.comment)
        if _stage_work_done(stage, status, apply_finished):
            return Action(ActionKind.AWAIT_GATE, stage)
        return Action(ActionKind.RUN_STAGE, stage)
    return Action(ActionKind.DONE)
