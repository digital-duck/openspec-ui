"""A folder and branch per change, for repos cloned from a URL.

Whether a repo has them follows from where its code is, never from a setting: inside the folder the store command clones into,
with its OpenSpec documents elsewhere. Any other repo is the developer's own folder and is worked in directly. Which worktrees
exist is asked of git and the disk each time, never stored. Nothing here prompts, and nothing is ever forced.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import threading
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

FOLDER = ".changes"  # in the clone folder, beside the clones
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SHOWN = 30  # names in one message

_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)  # git calls that change a clone, one at a time


class WorktreeError(RuntimeError):
    """A worktree cannot be made or removed; the message is safe to show."""


# --- where things are

def applies(code: Path, root: Path, worktree_dir: Path) -> bool:
    """Whether the changes of the repo with this code folder and OpenSpec root have their own worktrees."""
    code, root, base = code.resolve(), root.resolve(), worktree_dir.expanduser().resolve()
    if code == base or not code.is_relative_to(base) or code.relative_to(base).parts[0] == FOLDER:
        return False
    return (code / ".git").is_dir() and not root.is_relative_to(code)


def nameable(change: Optional[str]) -> bool:
    """Whether a folder and branch may be named after it."""
    return bool(change and _NAME.fullmatch(change))


def branch(change: str) -> str:
    return f"openspec/{change}"


def folder(code: Path, worktree_dir: Path, change: str) -> Path:
    base = worktree_dir.expanduser().resolve()
    return base / FOLDER / code.resolve().relative_to(base) / change


def exists(path: Path) -> bool:
    return (path / ".git").is_file()


# --- git

def _env() -> dict[str, str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GH_PROMPT_DISABLED": "1", "LC_ALL": "C"}
    env.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):  # of whoever started the engine
        env.pop(name, None)
    return env


def _run(argv: Sequence[str], cwd: Path, timeout: float = 60.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout, env=_env(),
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise WorktreeError(f"`{' '.join(argv[:3])}` did not finish within {timeout:g} seconds") from None
    except OSError as e:
        raise WorktreeError(f"cannot run `{argv[0]}`: {e}") from None


def _git(cwd: Path, *args: str, timeout: float = 60.0) -> str:
    done = _run(["git", *args], cwd, timeout)
    if done.returncode:
        raise WorktreeError((done.stderr.strip() or done.stdout.strip() or f"exit code {done.returncode}")[-1000:])
    return done.stdout


def _commit(cwd: Path, ref: str) -> Optional[str]:
    done = _run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd)
    return done.stdout.strip() or None if done.returncode == 0 else None


def _default(code: Path) -> str:
    """What a new branch starts from: the remote's default branch, or where the clone is."""
    done = _run(["git", "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], code)
    for ref in (done.stdout.strip(), "refs/remotes/origin/main", "refs/remotes/origin/master"):
        if ref and _commit(code, ref):
            return ref
    return "HEAD"


def _status(cwd: Path, *args: str) -> list[tuple[str, str]]:
    """(two-letter state, path) for everything git does not hold as it is on disk; a whole folder is one entry."""
    parts = _git(cwd, "status", "--porcelain", "-z", "--untracked-files=normal", *args).split("\0")
    out, i = [], 0
    while i < len(parts):
        if parts[i]:
            out.append((parts[i][:2], parts[i][3:]))
            i += parts[i][0] in "RC"  # followed by the old name
        i += 1
    return out


def names(paths: Sequence[str], limit: int = SHOWN) -> str:
    text = ", ".join(f"`{p.replace('`', chr(39))}`" for p in paths[:limit])
    return f"{text} and {len(paths) - limit} more" if len(paths) > limit else text


# --- making one

def lacking(code: Path) -> tuple[list[str], list[str]]:
    """What a new worktree does not get from the clone: (ignored and untracked files, files changed but not committed)."""
    found = _status(code, "--ignored")
    return sorted(p for s, p in found if s in ("!!", "??")), sorted(p for s, p in found if s not in ("!!", "??"))


def ensure(code: Path, path: Path, change: str) -> list[str]:
    """Make the worktree unless it is there. Returns what the user should know about a new one; raises WorktreeError."""
    with _locks[str(code)]:
        if exists(path):
            return []
        _git(code, "worktree", "prune")  # one whose folder was deleted by hand would be in the way
        notes = []
        try:
            _git(code, "fetch", "--quiet", "origin", timeout=120)
        except WorktreeError as e:
            notes.append(f"The clone could not be updated, so this change may start from an old state: {e}")
        name = branch(change)
        if _commit(code, f"refs/heads/{name}"):
            start = [str(path), name]
        elif _commit(code, f"refs/remotes/origin/{name}"):
            start = ["--track", "-b", name, str(path), f"origin/{name}"]
        else:
            start = ["--no-track", "-b", name, str(path), _default(code)]
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise WorktreeError(f"cannot create {path.parent}: {e}") from None
        _git(code, "worktree", "add", "--quiet", *start, timeout=600)
        absent, edited = lacking(code)
        if absent:
            notes.append(f"This change now has its own folder, {path}. The clone has files that are not in it, because git does "
                         f"not hold them: {names(absent)}. Add what the work needs.")
        if edited:
            notes.append(f"Changes in the clone that are not committed are not in this change's folder: {names(edited)}.")
        return notes


# --- what a change touches

def touched(code: Path, path: Path) -> set[str]:
    """The files a worktree changed since it left the default branch, committed or not."""
    base = _git(path, "merge-base", "HEAD", _default(code)).strip()
    changed = _git(path, "diff", "--name-only", "--no-renames", "-z", base).split("\0")
    new = _git(path, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    return {p for p in (*changed, *new) if p}


def all_touched(code: Path, worktree_dir: Path) -> dict[str, set[str]]:
    """`touched` for each worktree of the clone. One that cannot be read is left out."""
    base, found = folder(code, worktree_dir, "x").parent, {}
    for path in sorted(base.iterdir()) if base.is_dir() else ():
        if exists(path):
            try:
                found[path.name] = touched(code, path)
            except WorktreeError:
                continue
    return found


# --- merged, and removing one

def _merged_heads(code: Path, name: str) -> list[str]:
    """The last commit of each merged pull request of a branch, as GitHub has it."""
    def ask(field: str) -> subprocess.CompletedProcess:
        return _run(["gh", "pr", "list", "--head", name, "--state", "merged", "--limit", "5", "--json", field], code, timeout=30)

    done, old = ask("headRefOid"), False
    if done.returncode and "Unknown JSON field" in done.stderr:  # gh of 2022; with over 100 commits the last is not listed,
        done, old = ask("commits"), True  # which reads as not merged and so keeps the worktree
    if done.returncode:
        raise WorktreeError((done.stderr.strip() or done.stdout.strip() or f"gh exit code {done.returncode}")[-300:])
    found = json.loads(done.stdout)
    return [pr["commits"][-1]["oid"] for pr in found if pr["commits"]] if old else [pr["headRefOid"] for pr in found]


def merged(code: Path, change: str) -> tuple[Optional[bool], str]:
    """(True | False | None if it cannot be known, why not). Only GitHub can tell: git does not recognize a squash merge, and a
    branch without commits looks merged. The merge must be of the very commit the branch holds."""
    name = branch(change)
    tip = _commit(code, f"refs/heads/{name}") or _commit(code, f"refs/remotes/origin/{name}")
    try:
        heads = _merged_heads(code, name)
    except WorktreeError as e:
        return None, f"GitHub could not be asked: {e}"
    except (ValueError, KeyError, TypeError):
        return None, "GitHub could not be asked: unexpected `gh` output"
    if not heads:
        return False, f"GitHub knows no merged pull request for `{name}`"
    if tip not in heads:
        return False, f"`{name}` has commits that are not in the merged pull request"
    return True, ""


def unmerged(code: Path, change: str) -> Optional[str]:
    """Why a change others must start after is not merged; None if it is, or if it never had a branch here."""
    name = branch(change)
    if not (_commit(code, f"refs/heads/{name}") or _commit(code, f"refs/remotes/origin/{name}")):
        return None
    state, why = merged(code, change)
    if state:
        return None
    return f"`{change}` is not merged yet" if state is False else f"the merge of `{change}` could not be confirmed ({why})"


@dataclass(frozen=True)
class Removal:
    """Whether a worktree may go. `lost`: ignored files that would go with it. `by_hand`: commands, when only the merge is in doubt."""

    allowed: bool
    reason: str = ""
    lost: tuple[str, ...] = ()
    by_hand: tuple[str, ...] = ()


def removal(code: Path, path: Path, change: str) -> Removal:
    if not exists(path):
        return Removal(False, "This change has no worktree.")
    here = _run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"], path).stdout.strip()
    if here != branch(change):
        return Removal(False, f"The worktree is on `{here or 'no branch'}`, not on `{branch(change)}`.")
    left = [p for _, p in _status(path)]
    if left:
        return Removal(False, f"It has files that are not committed: {names(left)}.")
    state, why = merged(code, change)
    if not state:
        by_hand = () if "has commits" in why else (shlex.join(["git", "-C", str(code), "worktree", "remove", str(path)]),
                                                     shlex.join(["git", "-C", str(code), "branch", "-D", branch(change)]))
        return Removal(False, f"{why}.", by_hand=by_hand)
    return Removal(True, lost=tuple(sorted(p for s, p in _status(path, "--ignored") if s == "!!")))


def remove(code: Path, path: Path, change: str, seen: Sequence[str]) -> None:
    """Remove the worktree and its local branch if `removal` allows it and the user has `seen` every file that goes with it."""
    with _locks[str(code)]:
        found = removal(code, path, change)
        if not found.allowed:
            raise WorktreeError(found.reason)
        if new := [p for p in found.lost if p not in seen]:
            raise WorktreeError(f"More files would be lost than you were shown: {names(new)}. Look again.")
        _git(code, "worktree", "remove", str(path))  # never forced: git refuses if something appeared meanwhile
        _git(code, "branch", "-D", branch(change))  # its commit is the merged one; -d does not know a squash merge
