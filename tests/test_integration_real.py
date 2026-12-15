"""End-to-end proof with the REAL Claude Code CLI (design: tasks 8.1).

Costs a few API calls. Opt in:  OPENSPEC_UI_INTEGRATION=1 pytest -m integration -s
Flow: proposal stage -> agent question -> answer -> proposal gate ->
      request changes -> revision -> approve. Then the committed decision files and
      the stored trace are checked against what happened.
"""

import asyncio
import os
import shutil
from pathlib import Path

import pytest
from sqlmodel import SQLModel

from helpers import make_target_repo, settings_for
from openspec_ui.audit import decisions_dir, parse_decision_file
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.trace import render_trace
from openspec_ui.wiring import default_runner_factory

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("OPENSPEC_UI_INTEGRATION") != "1", reason="set OPENSPEC_UI_INTEGRATION=1 to run"),
    pytest.mark.skipif(shutil.which("claude") is None or shutil.which("openspec") is None, reason="needs claude and openspec CLIs"),
]

INTENT = (
    "Add a tiny command line option `--shout` to app.py that prints its greeting in upper case. "
    "IMPORTANT: before writing any artifact you MUST ask the human which test style to document, "
    "with exactly the options 'unit' and 'manual', by finishing your turn with status needs_answer."
)


def run(coro):
    return asyncio.run(coro)


def test_real_claude_pause_decide_resume(tmp_path):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    repo = SqlRepository(db)
    eng = Engine(repo, settings, default_runner_factory(settings))

    r = eng.create_run("add-shout-flag", INTENT)

    # 1. the agent must pause with a question instead of guessing
    r = run(eng.advance(r.id))
    assert r.state == "waiting_answer", f"agent did not ask; trace: {[e.payload for e in repo.list_events(r.id)]}"
    assert "unit" in " ".join(r.pending_question.get("options", [])).lower() + r.pending_question["question"].lower()

    # 2. answer -> same session resumes, produces the proposal, opens the gate
    eng.answer_question(r.id, "unit", user_id="wen")
    r = run(eng.advance(r.id))
    assert (r.state, r.pending_gate) == ("waiting_gate", "proposal"), repo.list_events(r.id)[-1].payload

    # 3. request changes -> revision -> gate reopens
    eng.submit_decision(r.id, "proposal", "request_changes", "State explicitly what is out of scope.", user_id="wen")
    r = run(eng.advance(r.id))
    assert (r.state, r.pending_gate) == ("waiting_gate", "proposal")

    # 4. approve
    eng.submit_decision(r.id, "proposal", "approve", "good", user_id="wen")

    # committed decision files match what happened, in order
    files = sorted(p.name for p in decisions_dir(r).iterdir())
    assert files == ["001-proposal-answer.md", "002-proposal-request_changes.md", "003-proposal-approve.md"]
    f2, c2 = parse_decision_file((decisions_dir(r) / files[1]).read_text())
    assert f2["user_id"] == "wen" and "out of scope" in c2

    # trace: ordered, honest, linked to commits, and shows the agent's real actions
    t = render_trace(repo.list_events(r.id))
    kinds = [e["kind"] for e in t["events"]]
    assert "question" in kinds and "file_edit" in kinds and kinds.count("finished") >= 3
    assert [e["seq"] for e in t["events"]] == sorted(e["seq"] for e in t["events"])
    assert all(len(e["commit_sha"]) == 40 for e in t["events"])
    proposal = Path(r.worktree_path) / "openspec/changes/add-shout-flag/proposal.md"
    assert proposal.exists() and "scope" in proposal.read_text().lower()
    print("\ncost-bearing events:", len(t["events"]), "| files:", files)
