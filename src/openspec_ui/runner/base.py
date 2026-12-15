"""The single runner interface (design D5) and a scripted fake for tests."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator, Callable, Optional, Protocol, Sequence

from .events import AgentEvent, EventKind


class AgentRunner(Protocol):
    def run_turn(
        self, workdir: Path, prompt: str, *, session_id: Optional[str] = None
    ) -> AsyncIterator[AgentEvent]:
        """Run one agent turn in workdir, streaming events.

        The turn ends with a FINISHED event whose data has `status`
        ("done" | "needs_answer" | "error") and `session_id`.
        """
        ...

    async def cancel(self) -> None:
        """Stop the running turn, if any. Events already emitted remain valid."""
        ...


class FakeRunner:
    """Scripted runner: each call to run_turn plays back the next scripted turn."""

    def __init__(
        self,
        turns: Sequence[Sequence[AgentEvent]],
        session_id: str = "fake-session",
        effects: Sequence[Optional[Callable[[Path], None]]] = (),
    ) -> None:
        """`effects[i]`, if given, runs against the workdir at the start of turn i
        (lets tests simulate the agent writing files)."""
        self._turns = [list(t) for t in turns]
        self._effects = list(effects)
        self._session_id = session_id
        self.calls: list[dict] = []
        self.cancelled = False

    async def run_turn(self, workdir: Path, prompt: str, *, session_id: Optional[str] = None):
        self.calls.append({"workdir": workdir, "prompt": prompt, "session_id": session_id})
        if not self._turns:
            raise AssertionError("FakeRunner has no more scripted turns")
        effect = self._effects.pop(0) if self._effects else None
        if effect:
            effect(workdir)
        for ev in self._turns.pop(0):
            if self.cancelled:
                return
            if ev.kind is EventKind.FINISHED and "session_id" not in ev.data:
                ev = AgentEvent(ev.kind, {**ev.data, "session_id": session_id or self._session_id})
            yield ev

    async def cancel(self) -> None:
        self.cancelled = True


def done_turn(*events: AgentEvent) -> list[AgentEvent]:
    """Helper: a scripted turn that ends with status done."""
    return [*events, AgentEvent(EventKind.FINISHED, {"status": "done"})]


def question_turn(question: str, options: Sequence[str] = ()) -> list[AgentEvent]:
    """Helper: a scripted turn that pauses with a question."""
    return [
        AgentEvent(EventKind.QUESTION, {"question": question, "options": list(options)}),
        AgentEvent(EventKind.FINISHED, {"status": "needs_answer"}),
    ]
