"""Real git repos in a temporary folder: a bare remote, a clone of it where the store command clones to, and a stand-in for `gh`."""
import json
import os
import subprocess
from pathlib import Path

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.test", "GIT_CONFIG_GLOBAL": "/dev/null"}


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def commit(cwd, name, text="x", message="work") -> str:
    (Path(cwd) / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-qm", message)
    return git(cwd, "rev-parse", "HEAD")


def make_clone(base: Path, worktree_dir: Path, name="code") -> Path:
    remote, seed = base / f"{name}.git", base / f"{name}-seed"
    git(base, "init", "-q", "--bare", "-b", "main", str(remote))
    git(base, "init", "-q", "-b", "main", str(seed))
    (seed / ".gitignore").write_text(".env\nnode_modules/\n")
    (seed / "api.py").write_text("one\n")
    git(seed, "add", ".")
    git(seed, "commit", "-qm", "start")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "-q", "origin", "main")
    worktree_dir.mkdir(parents=True, exist_ok=True)
    git(worktree_dir, "clone", "-q", str(remote), name)
    return (worktree_dir / name).resolve()


def fake_gh(folder: Path, monkeypatch, heads=(), fails: str = "", old: bool = False) -> Path:
    """`gh` that knows merged pull requests with these head commits; it logs its calls. `old`: one without `headRefOid`."""
    folder.mkdir(exist_ok=True)
    script, log = folder / "gh", folder / "gh.log"
    body = f"echo '{fails}' >&2; exit 1" if fails else f"echo '{json.dumps([{'headRefOid': h} for h in heads])}'"
    if old:
        commits = json.dumps([{"commits": [{"oid": "0" * 40}, {"oid": h}]} for h in heads])
        body = (f"case \"$*\" in *headRefOid*) echo 'Unknown JSON field: \"headRefOid\"' >&2; exit 1;; esac\n"
                f"echo '{commits}'")
    script.write_text(f"#!/bin/sh\necho \"$@\" >> '{log}'\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    return log
