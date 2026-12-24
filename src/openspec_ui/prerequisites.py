"""What a change says it must start after, for applying several changes in one go.

By convention one line of a change's `tasks.md`: "Start after `a` and `b` are done." Read from the files every time, never
stored. A single Apply does not look at it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Mapping, Optional

from zinet.openspec.reader import parse_tasks

from .phase import change_state

_LINE = re.compile(r"^Start after\b.*$", re.M)
_NAMED = re.compile(r"`([^`]+)`")


def _tasks_text(root: Path, change: str) -> str:
    path = root / "openspec" / "changes" / change / "tasks.md"
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def prerequisites(root: Path, change: str) -> list[str]:
    """The names in backticks on the first "Start after" line; none without such a line."""
    line = _LINE.search(_tasks_text(root, change))
    return list(dict.fromkeys(_NAMED.findall(line.group()))) if line else []


def ordered(names: list[str], needs: Mapping[str, list[str]]) -> list[str]:
    """`names` in their own order, except that each comes after those of them it needs. Names that wait for each other, and
    what follows them, come last: none of them can start."""
    left, out = list(names), []
    while left:
        ready = next((n for n in left if not any(p in left for p in needs.get(n, []))), None)
        if ready is None:
            return out + left
        left.remove(ready)
        out.append(ready)
    return out


def _waits_for(start: str, target: str, needs: Mapping[str, list[str]]) -> bool:
    """Whether `start` needs `target`, directly or through others."""
    seen, todo = set(), [start]
    while todo:
        for name in needs.get(todo.pop(), []):
            if name == target:
                return True
            if name not in seen:
                seen.add(name)
                todo.append(name)
    return False


def _not_done(root: Path, name: str) -> Optional[str]:
    """Why a prerequisite is not done, or None when it is archived or all its tasks are ticked."""
    state = change_state(root, name)
    if state == "archived":
        return None
    if state != "open":
        return f"`{name}` is neither an active nor an archived change"
    tasks = parse_tasks(_tasks_text(root, name))
    done = sum(1 for finished, _ in tasks if finished)
    if tasks and done == len(tasks):
        return None
    return f"`{name}` is not done ({done} of {len(tasks)} tasks)" if tasks else f"`{name}` is not done (it has no tasks)"


def blocked(root: Path, change: str, queued: list[str],
            unmerged: Callable[[str], Optional[str]] = lambda _: None) -> Optional[str]:
    """Why `change` cannot start now, naming each prerequisite that is not done; None when it can. `queued`: the changes of
    the same queue, among which a circle is pointed out. `unmerged` says why a finished one's code is not there yet, if so."""
    needs = {n: prerequisites(root, n) for n in {change, *queued}}
    reasons = []
    for name in needs[change]:
        if why := _not_done(root, name) or unmerged(name):
            circle = name == change or _waits_for(name, change, needs)
            reasons.append(why + (", and it waits for this change" if circle else ""))
    return "; ".join(reasons) or None
