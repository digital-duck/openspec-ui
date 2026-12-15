import asyncio
import json
import subprocess
from pathlib import Path

from sqlmodel import SQLModel

from helpers import PY, change_dir, happy_runner, make_target_repo, msg, settings_for, write_proposal
from openspec_ui.audit import decisions_dir, parse_decision_file, reindex_change
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.runner.base import FakeRunner, done_turn
from openspec_ui.runner.events import AgentEvent, EventKind
from openspec_ui.runner.parser import parse_line
from openspec_ui.trace import TRACE_SCOPE, render_trace


def run(c):
    return asyncio.run(c)


def build(tmp_path, runner, name="a.sqlite", test_cmd=None):
    repo_dir = make_target_repo(tmp_path)
    settings = settings_for(tmp_path, repo_dir, test_cmd)
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    repo = SqlRepository(db)
    return Engine(repo, settings, lambda: runner), repo, settings


def git_out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def full_run(eng):
    r = eng.create_run("demo", "x")
    while True:
        r = run(eng.advance(r.id))
        if r.state == "done":
            return r
        eng.submit_decision(r.id, r.pending_gate, "approve", user_id="wen")


def test_approval_leaves_committed_file(tmp_path):
    eng, repo, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    r = run(eng.advance(r.id))
    d = eng.submit_decision(r.id, "proposal", "approve", "looks good", user_id="wen")
    p = Path(r.worktree_path) / d.file_path
    fields, comment = parse_decision_file(p.read_text())
    assert fields["gate"] == "proposal" and fields["type"] == "approve"
    assert fields["user_id"] == "wen" and fields["decided_at"].endswith("+00:00")
    assert comment == "looks good"
    # committed on the run branch, and the sha matches
    assert git_out(r.worktree_path, "status", "--porcelain") == ""
    assert git_out(r.worktree_path, "rev-parse", "HEAD") == d.commit_sha
    assert git_out(r.worktree_path, "branch", "--show-current") == r.branch


def test_history_is_append_only(tmp_path):
    runner = FakeRunner([done_turn(msg("1")), done_turn(msg("2"))], effects=[write_proposal, None])
    eng, repo, _ = build(tmp_path, runner)
    r = eng.create_run("demo", "x")
    run(eng.advance(r.id))
    eng.submit_decision(r.id, "proposal", "request_changes", "tighten")
    first = (decisions_dir(r) / "001-proposal-request_changes.md").read_text()
    run(eng.advance(r.id))
    eng.submit_decision(r.id, "proposal", "approve")
    names = sorted(p.name for p in decisions_dir(r).iterdir())
    assert names == ["001-proposal-request_changes.md", "002-proposal-approve.md"]
    assert (decisions_dir(r) / names[0]).read_text() == first  # earlier record untouched
    assert len(git_out(r.worktree_path, "log", "--oneline", "--", "openspec/changes/demo/decisions").splitlines()) == 2


def test_trace_is_ordered_linked_and_honestly_labelled(tmp_path):
    eng, repo, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    run(eng.advance(r.id))
    t = render_trace(repo.list_events(r.id))
    assert t["scope"] == TRACE_SCOPE and "not captured" in t["scope"]
    assert [e["seq"] for e in t["events"]] == sorted(e["seq"] for e in t["events"])
    assert all(e["stage"] == "proposal" and len(e["commit_sha"]) == 40 for e in t["events"])
    assert not any(w in json.dumps(t).lower() for w in ("thinking", "reasoning_content", "thought"))


def test_parser_drops_thinking_blocks():
    line = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "thinking", "thinking": "secret chain of thought"},
        {"type": "text", "text": "visible"},
    ]}})
    evs = parse_line(line)
    assert [e.data for e in evs] == [{"text": "visible"}]


def test_after_tests_decision_references_evidence(tmp_path):
    fail = f"{PY} -c \"import sys; print('2 failed'); sys.exit(1)\""
    eng, repo, _ = build(tmp_path, happy_runner(), test_cmd=fail)
    r = full_run(eng)
    d = [x for x in repo.list_decisions(r.id) if x.gate == "after_tests"][0]
    fields, _ = parse_decision_file((Path(r.worktree_path) / d.file_path).read_text())
    assert fields["evidence_exit_code"] == 1
    ev_file = decisions_dir(r) / fields["evidence_file"]
    assert "2 failed" in ev_file.read_text()
    assert git_out(r.worktree_path, "ls-files", str(ev_file.relative_to(r.worktree_path)))  # committed


def test_reindex_rebuilds_empty_database_from_files(tmp_path):
    eng, repo, settings = build(tmp_path, happy_runner())
    r = full_run(eng)
    original = [(d.gate, d.type, d.user_id, d.comment) for d in repo.list_decisions(r.id)]

    fresh = SqlRepository(make_engine(settings.__class__(**{**settings.__dict__, "database_url": f"sqlite:///{tmp_path / 'new.sqlite'}"})))
    SQLModel.metadata.create_all(fresh._engine)
    report = reindex_change(fresh, change_dir(Path(r.worktree_path)))
    assert len(report.restored_decisions) == 5 and not report.discrepancies
    assert [(d.gate, d.type, d.user_id, d.comment) for d in fresh.list_decisions(r.id)] == original
    assert fresh.list_test_evidence(r.id)[0].exit_code == 0
    # idempotent
    again = reindex_change(fresh, change_dir(Path(r.worktree_path)))
    assert not again.restored_decisions and not again.discrepancies


def test_reindex_reports_conflict_and_trusts_files(tmp_path):
    eng, repo, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    r = run(eng.advance(r.id))
    d = eng.submit_decision(r.id, "proposal", "approve", "ok", user_id="wen")
    d.type = "request_changes"  # tamper with the index
    repo.update_decision(d)
    report = reindex_change(repo, change_dir(Path(r.worktree_path)))
    assert len(report.discrepancies) == 1 and "file wins" in report.discrepancies[0]
    assert repo.list_decisions(r.id)[0].type == "approve"
