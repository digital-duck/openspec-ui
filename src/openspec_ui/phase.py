"""Which phase of the work a change is in, read from its files and the log. Derived every time, never stored, blocks nothing."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from zinet.openspec.reader import parse_tasks

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
APPLY_COMMAND = "/openspec-apply-change"


def applied(change: str, messages: list[tuple[str, Optional[str]]]) -> bool:
    """Whether an apply was sent for `change`; `messages` are (text, change selected when it was sent)."""
    for text, selected in messages:
        words = text.split()
        if not words or words[0] != APPLY_COMMAND:
            continue
        named = words[1] if len(words) > 1 and not words[1].startswith("[") else selected
        if named == change:
            return True
    return False


def phase(root: Path, change: Optional[str], was_applied: bool = False) -> str:
    """explore | design | build | archive, for a change of the OpenSpec root that holds `openspec/`."""
    if not change or not _NAME.fullmatch(change):
        return "explore"
    changes = root / "openspec" / "changes"
    folder = changes / change
    if not folder.is_dir():
        archived = (changes / "archive").glob(f"*-{change}")
        dated = re.compile(rf"\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(change)}")
        if (changes / "archive" / change).is_dir() or any(dated.fullmatch(p.name) for p in archived):
            return "archive"
        return "explore"
    tasks_file = folder / "tasks.md"
    tasks = parse_tasks(tasks_file.read_text(encoding="utf-8", errors="replace")) if tasks_file.is_file() else []
    done = sum(1 for finished, _ in tasks if finished)
    if tasks and done == len(tasks):
        return "archive"
    if was_applied or done:
        return "build"
    planned = any((folder / f"{name}.md").is_file() for name in ("proposal", "design", "tasks")) or any(folder.glob("specs/**/*.md"))
    return "design" if planned else "explore"
