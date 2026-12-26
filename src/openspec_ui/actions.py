"""The Console's workflow buttons: what each one asks the agent. A button is only a shortcut for typing; none has to
come before another."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from .phase import APPLY_COMMAND, ARCHIVE_COMMAND, change_state

LABELS = {"explore": "Explore", "design": "Design", "apply": "Apply", "archive": "Archive", "save": "Save exploration"}
STEPS = ("explore", "design", "apply", "archive")  # the workflow's order; the buttons never move
FITS = {"explore": "explore", "design": "design", "build": "apply", "archive": "archive"}  # phase -> the step to highlight
_CHANGE_NAME = re.compile(r"[a-z0-9]+([_-]+[a-z0-9]+)*")  # older changes are named `<repo>__<change>`


SYNC_NOW = ("Sync the specs of this change into the main specs now if they need syncing, and do not ask me whether to sync. "
            "If they cannot be synced, or are already synced, go on as the skill says.")


def prompt(action: str, repo: str, root: Path, change: Optional[str], name: Optional[str] = None, sync_now: bool = False) -> str:
    """The text sent for `action`. Raises ValueError when there is nothing for it to act on.
    `sync_now` (Archive only) answers the archive's sync question ahead of time."""
    store, state = f"(store `{repo}`)", change_state(root, change)
    if action == "save":
        target = (name or "").strip()
        if not _CHANGE_NAME.fullmatch(target):
            raise ValueError("name the change to save into, in kebab-case")
        if change_state(root, target) == "archived":
            raise ValueError(f"{target} is archived; save into an open or a new change")
        return (f"Save what we explored as `explore.md` of change `{target}` {store}. Create the change with "
                "`openspec new change` if it does not exist. Summarize the findings, options and decisions of this "
                "conversation, and write nothing else.")
    if action not in STEPS:
        raise ValueError(f"unknown action {action!r}")
    if action == "explore":
        return " ".join(w for w in ("/openspec-explore", change if state else None, store) if w)
    if state == "archived":
        raise ValueError(f"{change} is archived")
    if action == "design":
        return " ".join(w for w in ("/openspec-propose", change if state else None, store) if w)
    if state != "open":
        raise ValueError("pick a change in the Changes view first")
    command = APPLY_COMMAND if action == "apply" else ARCHIVE_COMMAND
    text = f"{command} {change} {store}"
    return f"{text}\n\n{SYNC_NOW}" if action == "archive" and sync_now else text


def change_request(repo: str, root: Path, change: str, document: str, path: str, comment: str) -> str:
    """The text sent when the user asks for a change to one document. `path` is relative to `openspec/`."""
    if not comment.strip():
        raise ValueError("say what should change")
    if change_state(root, change) != "open":
        raise ValueError(f"{change} is not an open change")
    return (f"/openspec-update-change {change} (store `{repo}`)\n\nChange requested to the {document} document "
            f"(`openspec/{path}`):\n\n{comment.strip()}")


def late_answer(entry: dict[str, Any], answers: dict[str, str]) -> str:
    """The text that brings the agent an answer to a question its turn no longer waits for."""
    lines = "\n".join(f"- {q['question']}\n  Answer: {answers[q['question']]}" for q in entry["questions"])
    return f"My answer to what you asked earlier (it is recorded as decision `{entry['id']}`); go on from there:\n\n{lines}"


def listed(repo: str, root: Path, change: Optional[str], phase: str, talked: bool, sync_now: bool = False) -> list[dict[str, Any]]:
    """The buttons in order: [{id, label, enabled, suggested, hint}]. The hint is what will be sent, or why not."""
    found = []
    for action in (*STEPS, "save"):
        try:
            if action == "save":
                enabled, hint = talked, "Keep this exploration as a change's explore.md" if talked else "Nothing explored yet"
            else:
                enabled, hint = True, prompt(action, repo, root, change, sync_now=sync_now)
        except ValueError as e:
            enabled, hint = False, str(e)
        found.append({"id": action, "label": LABELS[action], "enabled": enabled, "suggested": action == FITS[phase], "hint": hint})
    return found
