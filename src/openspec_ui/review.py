"""Read-only views for reviewers: change artifacts, diff, evidence.

Nothing here writes to the database, the worktree, or git.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .db.models import Run, TestEvidence
from .runner.worktree import diff_against_base

MAX_ARTIFACT_CHARS = 200_000


def _read_confined(root: Path, path: Path) -> tuple[str, bool] | None:
    """Return (text, truncated) if `path` is a regular file inside `root`, else None."""
    try:
        real = path.resolve(strict=True)
        real.relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    if not real.is_file():
        return None
    text = real.read_text(errors="replace")
    if len(text) > MAX_ARTIFACT_CHARS:
        return text[:MAX_ARTIFACT_CHARS], True
    return text, False


def change_dir(run: Run) -> Path:
    return Path(run.worktree_path) / "openspec" / "changes" / run.change_name


def artifacts_for(run: Run) -> list[dict[str, Any]]:
    root = change_dir(run)
    entries: list[dict[str, Any]] = []

    def entry(artifact: str, rel: str, capability: str | None = None) -> dict[str, Any]:
        got = _read_confined(root, root / rel)
        return {
            "id": artifact, "path": rel, "capability": capability,
            "exists": got is not None, "text": got[0] if got else None, "truncated": bool(got and got[1]),
        }

    entries.append(entry("proposal", "proposal.md"))
    specs_dir = root / "specs"
    spec_files = sorted(specs_dir.rglob("spec.md")) if specs_dir.is_dir() else []
    if spec_files:
        for f in spec_files:
            rel = str(f.relative_to(root))
            entries.append(entry("specs", rel, str(f.parent.relative_to(specs_dir))))
    else:
        entries.append({"id": "specs", "path": "specs", "capability": None, "exists": False, "text": None, "truncated": False})
    entries.append(entry("design", "design.md"))
    entries.append(entry("tasks", "tasks.md"))
    return entries


def diff_for(run: Run) -> dict[str, Any]:
    result = diff_against_base(Path(run.worktree_path), Path(run.target_repo))
    return {"base": result.base, "diff": result.diff, "files": result.files, "truncated": result.truncated}


def evidence_out(e: TestEvidence) -> dict[str, Any]:
    return {
        "id": str(e.id), "command": e.command, "exit_code": e.exit_code, "passed": e.exit_code == 0,
        "at": e.created_at.isoformat(), "output": e.output,
    }
