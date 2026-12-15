"""Isolated git worktree per run (design D4). Never touches the user's checkout."""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path


class GitError(RuntimeError):
    pass


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


@dataclass(frozen=True)
class Worktree:
    repo: Path
    path: Path
    branch: str


def create_worktree(repo: Path, change_name: str, base_dir: Path, base_ref: str = "HEAD") -> Worktree:
    """Create a worktree on a new branch `ui/<change>-<id>` under base_dir."""
    repo = Path(repo).resolve()
    short = uuid.uuid4().hex[:8]
    branch = f"ui/{change_name}-{short}"
    path = Path(base_dir).resolve() / f"{change_name}-{short}"
    path.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "worktree", "add", "-b", branch, str(path), base_ref)
    return Worktree(repo=repo, path=path, branch=branch)


def remove_worktree(wt: Worktree, delete_branch: bool = False) -> None:
    git(wt.repo, "worktree", "remove", "--force", str(wt.path))
    if delete_branch:
        git(wt.repo, "branch", "-D", wt.branch)


def head_sha(path: Path) -> str:
    return git(path, "rev-parse", "HEAD")


def commit_all(path: Path, message: str) -> str:
    """Commit every change in the worktree (if any) and return the HEAD sha."""
    git(path, "add", "-A")
    if git(path, "status", "--porcelain"):
        git(path, "commit", "-q", "-m", message)
    return head_sha(path)


def commit_paths(path: Path, paths: list[Path], message: str) -> str:
    """Commit only `paths` (files under the worktree); return the new HEAD sha."""
    rel = [str(Path(p).resolve().relative_to(path.resolve())) for p in paths]
    git(path, "add", "--", *rel)
    git(path, "commit", "-q", "-m", message, "--", *rel)
    return head_sha(path)


MAX_DIFF_CHARS = 400_000


@dataclass(frozen=True)
class DiffResult:
    base: str | None
    diff: str
    files: list[dict]
    truncated: bool = False


def diff_against_base(worktree: Path, repo: Path) -> DiffResult:
    """Unified diff of the worktree's HEAD against its merge-base with the target repo's HEAD.

    Read-only. Known limit: after the run branch is merged into the target branch the
    merge-base moves up and the diff becomes empty.
    """
    try:
        base = git(worktree, "merge-base", "HEAD", git(Path(repo), "rev-parse", "HEAD"))
    except GitError:
        return DiffResult(None, "", [])
    head = head_sha(worktree)
    if base == head:
        return DiffResult(base, "", [])
    files = []
    for line in git(worktree, "diff", "--numstat", base, head).splitlines():
        added, removed, path = line.split("\t", 2)
        files.append({
            "path": path,
            "added": None if added == "-" else int(added),  # binary files report "-"
            "removed": None if removed == "-" else int(removed),
        })
    text = git(worktree, "diff", base, head)
    truncated = len(text) > MAX_DIFF_CHARS
    return DiffResult(base, text[:MAX_DIFF_CHARS] if truncated else text, files, truncated)
