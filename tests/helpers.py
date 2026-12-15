"""Shared test scaffolding: a target repo with OpenSpec, and scripted agent effects."""

import subprocess
import sys
from pathlib import Path

from openspec_ui.config import Settings
from openspec_ui.runner.base import FakeRunner, done_turn, question_turn
from openspec_ui.runner.events import AgentEvent, EventKind

PY = sys.executable


def make_target_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "target"
    (repo / "openspec" / "changes").mkdir(parents=True)
    (repo / "openspec" / "specs").mkdir()
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n")
    (repo / "app.py").write_text("print('hi')\n")
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                 ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    (repo / "openspec" / "changes" / ".gitkeep").write_text("")
    return repo


def settings_for(tmp_path: Path, repo: Path, test_cmd: str = None) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'db.sqlite'}",
        target_repo=repo,
        worktree_dir=tmp_path / "wts",
        test_command=test_cmd or f"{PY} -c \"print('1 passed')\"",
    )


def change_dir(workdir: Path, name: str = "demo") -> Path:
    return workdir / "openspec" / "changes" / name


def write_proposal(workdir: Path) -> None:
    (change_dir(workdir) / "proposal.md").write_text("# Proposal\n")


def write_design(workdir: Path) -> None:
    d = change_dir(workdir)
    (d / "specs" / "cap").mkdir(parents=True, exist_ok=True)
    (d / "specs" / "cap" / "spec.md").write_text("# Spec\n")
    (d / "design.md").write_text("# Design\n")


def write_tasks(workdir: Path) -> None:
    (change_dir(workdir) / "tasks.md").write_text("# Tasks\n- [ ] 1.1 do it\n")


def write_code(workdir: Path) -> None:
    (workdir / "feature.py").write_text("x = 1\n")


def msg(text: str) -> AgentEvent:
    return AgentEvent(EventKind.MESSAGE, {"text": text})


def happy_runner() -> FakeRunner:
    """Four agent turns: proposal, design, tasks, apply."""
    return FakeRunner(
        [done_turn(msg("p")), done_turn(msg("d")), done_turn(msg("t")), done_turn(msg("a"))],
        effects=[write_proposal, write_design, write_tasks, write_code],
    )
