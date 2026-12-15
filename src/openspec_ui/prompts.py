"""Stage prompts for the agent. Plain text; no secrets, no repo content."""

from __future__ import annotations

from typing import Optional

_COMMON = (
    "You are working inside an OpenSpec project in the current directory. "
    "Use `openspec instructions <artifact> --change {change} --json` to get the template and "
    "rules for each artifact, and write the artifact files it names. "
    "If something is ambiguous, ask via needs_answer instead of guessing."
)

_STAGE = {
    "proposal": "Create the `proposal` artifact for change `{change}`.\n\nHuman intent:\n{intent}",
    "design": "Create the `specs` and `design` artifacts for change `{change}`, following the approved proposal.",
    "tasks": "Create the `tasks` artifact for change `{change}`, following the approved specs and design.",
    "apply": (
        "Implement the tasks in change `{change}` (see its tasks.md). Mark each task `- [x]` as "
        "you complete it. Keep changes minimal. Do not run the test suite; the harness runs it afterwards."
    ),
}


def stage_prompt(stage: str, change: str, intent: Optional[str], feedback: Optional[str] = None) -> str:
    body = _STAGE[stage].format(change=change, intent=intent or "(none given)")
    parts = [_COMMON.format(change=change), body]
    if feedback:
        parts.append(
            "The reviewer requested changes to your previous output. Revise the artifacts accordingly.\n"
            f"Reviewer comment:\n{feedback}"
        )
    return "\n\n".join(parts)
