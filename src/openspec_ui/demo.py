"""Scripted demo agent: lets you rehearse the whole gate flow with no API calls.

`openspec-ui serve --demo` swaps this in for Claude Code. It writes plausible OpenSpec
artifacts and a small code change, asks one question during the proposal stage so the
question card can be shown, and honours reviewer feedback. Its messages are labelled.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import AsyncIterator, Optional

from .runner.events import AgentEvent, EventKind

_LABEL = "[demo agent]"


def _change_name(prompt: str, workdir: Path) -> str:
    m = re.search(r"change `([a-z0-9-]+)`", prompt)
    if m:
        return m.group(1)
    dirs = [p.name for p in (workdir / "openspec" / "changes").iterdir() if p.is_dir() and p.name != "archive"]
    return dirs[0]


def _proposal(change: str, tests: str, note: str) -> str:
    return (
        f"# Proposal\n\n## Why\n\nDemo proposal for `{change}`.\n\n## What Changes\n\n- A small, reviewable change.\n\n"
        f"## Capabilities\n\n### New Capabilities\n- `demo-cap`: demo behavior\n\n### Modified Capabilities\n\n"
        f"## Impact\n\n- Tests: {tests}\n{note}"
    )


class DemoRunner:
    def __init__(self) -> None:
        self._tests: dict[str, str] = {}  # change -> answer given to the proposal question
        self._asked: set[str] = set()

    async def cancel(self) -> None:  # demo turns are instantaneous
        return None

    async def run_turn(self, workdir: Path, prompt: str, *, session_id: Optional[str] = None) -> AsyncIterator[AgentEvent]:
        workdir = Path(workdir)
        change = _change_name(prompt, workdir)
        root = workdir / "openspec" / "changes" / change
        sid = session_id or f"demo-{change}"
        feedback = prompt.split("Reviewer comment:\n", 1)[1].strip() if "Reviewer comment:" in prompt else None
        note = f"\n_Revised after review: {feedback}_\n" if feedback else ""

        def say(text: str) -> AgentEvent:
            return AgentEvent(EventKind.MESSAGE, {"text": f"{_LABEL} {text}"})

        def write(path: Path, text: str) -> AgentEvent:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            return AgentEvent(EventKind.FILE_EDIT, {"tool": "Write", "path": str(path), "input": {"file_path": str(path)}})

        is_stage = any(k in prompt for k in ("Create the `proposal`", "`specs` and `design`", "`tasks` artifact", "Implement the tasks"))
        if not is_stage:  # a resumed session: the prompt is the human's answer to our question
            self._tests[change] = prompt.strip()
            yield say(f"Thanks, using: {prompt.strip()}.")
            yield write(root / "proposal.md", _proposal(change, self._tests[change], ""))
        elif "Create the `proposal`" in prompt:
            if change not in self._asked:
                self._asked.add(change)
                yield say("The intent leaves one choice open.")
                yield AgentEvent(EventKind.QUESTION, {"question": "Which kind of tests should the proposal commit to?",
                                                      "options": ["unit", "manual"]})
                yield AgentEvent(EventKind.FINISHED, {"status": "needs_answer", "session_id": sid})
                return
            yield say("Revising the proposal." if feedback else "Drafting the proposal.")
            yield write(root / "proposal.md", _proposal(change, self._tests.get(change, "unit"), note))
        elif "`specs` and `design`" in prompt:
            yield say("Writing specs and design.")
            yield write(root / "specs" / "demo-cap" / "spec.md",
                        "# Spec Delta\n\n## Purpose\n\nDemo capability for review.\n\n## ADDED Requirements\n\n"
                        "### Requirement: Demo works\nThe system SHALL work.\n\n#### Scenario: It works\n"
                        f"- **WHEN** used\n- **THEN** it works\n{note}")
            yield write(root / "design.md", f"# Design\n\n## Context\n\nDemo.\n\n## Decisions\n\nKeep it small.\n{note}")
        elif "`tasks` artifact" in prompt:
            yield say("Writing tasks.")
            yield write(root / "tasks.md", f"# Tasks\n\n## 1. Demo\n\n- [ ] 1.1 Add the demo feature and verify it\n{note}")
        else:  # apply
            yield say("Implementing the task list.")
            revised = "# revised after review\n" if feedback else ""
            yield write(workdir / "demo_feature.py", f"def greet():\n    return 'hello from the demo agent'\n{revised}")
            tasks = root / "tasks.md"
            if tasks.exists():
                tasks.write_text(tasks.read_text().replace("- [ ]", "- [x]"))
        yield AgentEvent(EventKind.FINISHED, {"status": "done", "session_id": sid})


def demo_chat(engine):
    """The Console chat for `serve --demo`: a fixed reply, so the demo makes no API calls."""
    from .agent.base import FakeAgent
    from .chat import ChatService
    from .roadmap import RoadmapTool
    from .runner.events import AgentEvent, EventKind

    reply = AgentEvent(EventKind.MESSAGE, {"text": "Demo mode: no agent is running. Start without `--demo` to talk to Claude Code."})
    return ChatService(engine.repo, engine.settings, RoadmapTool(engine.settings.graph_store_binary),
                       runner_factory=lambda: FakeAgent([[reply]]), sign_in=lambda: None)
