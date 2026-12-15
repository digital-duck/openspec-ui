"""Thin wrapper over the `openspec` CLI.

OpenSpec's own status output is the source for stage progress (spec: agent-runner,
"OpenSpec status drives stage progress"). Nothing here keeps a second copy of state.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class OpenSpecError(RuntimeError):
    pass


@dataclass(frozen=True)
class Artifact:
    id: str
    status: str  # ready | blocked | done
    requires: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChangeStatus:
    change_name: str
    schema_name: str
    change_root: Path
    artifacts: tuple[Artifact, ...]
    is_planning_complete: bool

    def ready(self) -> list[str]:
        """Artifact ids that can be produced now, in the schema's order."""
        return [a.id for a in self.artifacts if a.status == "ready"]

    def done(self) -> list[str]:
        return [a.id for a in self.artifacts if a.status == "done"]


def _run(args: Sequence[str], cwd: Path, binary: str) -> str:
    try:
        proc = subprocess.run([binary, *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    except FileNotFoundError as e:
        raise OpenSpecError(f"openspec binary not found: {binary}") from e
    if proc.returncode != 0:
        raise OpenSpecError((proc.stdout + proc.stderr).strip() or f"openspec {' '.join(args)} failed")
    return proc.stdout


def parse_status(raw: str) -> ChangeStatus:
    try:
        d = json.loads(raw)
        return ChangeStatus(
            change_name=d["changeName"],
            schema_name=d["schemaName"],
            change_root=Path(d["changeRoot"]),
            artifacts=tuple(
                Artifact(a["id"], a["status"], tuple(a.get("requires", ()))) for a in d["artifacts"]
            ),
            is_planning_complete=bool(d.get("isPlanningComplete")),
        )
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise OpenSpecError(f"unexpected openspec status output: {e}") from e


def change_status(repo: Path, change_name: str, binary: str = "openspec") -> ChangeStatus:
    return parse_status(_run(["status", "--change", change_name, "--json"], repo, binary))


def new_change(repo: Path, change_name: str, binary: str = "openspec") -> None:
    if not _NAME_RE.match(change_name):
        raise OpenSpecError(f"invalid change name {change_name!r} (use kebab-case)")
    _run(["new", "change", change_name], repo, binary)


def change_exists(repo: Path, change_name: str, binary: str = "openspec") -> bool:
    try:
        change_status(repo, change_name, binary)
        return True
    except OpenSpecError:
        return False
