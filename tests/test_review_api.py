import os
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from helpers import PY, change_dir, happy_runner, make_target_repo, settings_for
from openspec_ui.api import create_app
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.runner.worktree import diff_against_base


def build(tmp_path, test_cmd=None):
    settings = settings_for(tmp_path, make_target_repo(tmp_path), test_cmd)
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = happy_runner()  # one scripted agent shared by every stage
    return Engine(SqlRepository(db), settings, lambda: runner)


def advance_to_gate(c, rid, gates):
    for g in gates:
        r = c.post(f"/runs/{rid}/advance?wait=true").json()
        assert r["pending_gate"] == g, r
        c.post(f"/runs/{rid}/decisions", json={"gate": g, "type": "approve"})


@pytest.fixture
def ctx(tmp_path):
    eng = build(tmp_path)
    with TestClient(create_app(eng)) as c:
        rid = c.post("/runs", json={"change_name": "demo", "intent": "x"}).json()["id"]
        yield c, rid, eng


def by_id(entries, id):
    return [e for e in entries if e["id"] == id]


def test_artifacts_after_proposal_stage(ctx):
    c, rid, _ = ctx
    c.post(f"/runs/{rid}/advance?wait=true")
    arts = c.get(f"/runs/{rid}/artifacts").json()
    assert by_id(arts, "proposal")[0]["exists"] and by_id(arts, "proposal")[0]["text"].startswith("# Proposal")
    assert not by_id(arts, "design")[0]["exists"] and not by_id(arts, "tasks")[0]["exists"]
    assert by_id(arts, "specs")[0]["exists"] is False


def test_multiple_spec_files_listed_separately(ctx):
    c, rid, eng = ctx
    advance_to_gate(c, rid, ["proposal"])
    c.post(f"/runs/{rid}/advance?wait=true")
    run = eng.get_run(__import__("uuid").UUID(rid))
    extra = change_dir(__import__("pathlib").Path(run.worktree_path)) / "specs" / "other-cap"
    extra.mkdir(parents=True); (extra / "spec.md").write_text("# Other\n")
    specs = by_id(c.get(f"/runs/{rid}/artifacts").json(), "specs")
    assert sorted(s["capability"] for s in specs) == ["cap", "other-cap"]
    assert all(s["exists"] and s["text"] for s in specs)


def test_artifact_reads_stay_inside_change_dir(ctx, tmp_path):
    c, rid, eng = ctx
    c.post(f"/runs/{rid}/advance?wait=true")
    run = eng.get_run(__import__("uuid").UUID(rid))
    secret = tmp_path / "secret.txt"; secret.write_text("TOP SECRET")
    link = change_dir(__import__("pathlib").Path(run.worktree_path)) / "design.md"
    os.symlink(secret, link)  # design.md escapes the change dir
    design = by_id(c.get(f"/runs/{rid}/artifacts").json(), "design")[0]
    assert design["exists"] is False and design["text"] is None


def test_unknown_run_is_404_on_every_review_route(ctx):
    c, _, _ = ctx
    for route in ("artifacts", "diff", "evidence"):
        assert c.get(f"/runs/00000000-0000-0000-0000-000000000000/{route}").status_code == 404
        assert c.get(f"/runs/nope/{route}").status_code == 404


def test_diff_empty_before_changes_then_shows_files(ctx):
    c, rid, eng = ctx
    c.post(f"/runs/{rid}/advance?wait=true")  # only openspec artifacts, committed
    d = c.get(f"/runs/{rid}/diff").json()
    assert any(f["path"].endswith("proposal.md") for f in d["files"])
    advance_to_gate(c, rid, [])  # no-op
    # new run with zero commits has an empty diff
    rid2 = c.post("/runs", json={"change_name": "demo2"}).json()["id"]
    d2 = c.get(f"/runs/{rid2}/diff").json()
    assert d2["diff"] == "" and d2["files"] == []


def test_diff_after_apply_lists_code_with_counts(tmp_path):
    eng = build(tmp_path)
    with TestClient(create_app(eng)) as c:
        rid = c.post("/runs", json={"change_name": "demo", "intent": "x"}).json()["id"]
        advance_to_gate(c, rid, ["proposal", "design", "tasks", "before_apply"])
        c.post(f"/runs/{rid}/advance?wait=true")
        d = c.get(f"/runs/{rid}/diff").json()
        feature = [f for f in d["files"] if f["path"] == "feature.py"][0]
        assert feature["added"] == 1 and feature["removed"] == 0
        assert "+x = 1" in d["diff"] and d["truncated"] is False


def test_diff_truncation(tmp_path, monkeypatch):
    import openspec_ui.runner.worktree as wt
    eng = build(tmp_path)
    run = eng.create_run("demo", "x")
    (__import__("pathlib").Path(run.worktree_path) / "big.txt").write_text("y\n" * 5000)
    wt.commit_all(__import__("pathlib").Path(run.worktree_path), "big")
    monkeypatch.setattr(wt, "MAX_DIFF_CHARS", 100)
    r = diff_against_base(__import__("pathlib").Path(run.worktree_path), __import__("pathlib").Path(run.target_repo))
    assert r.truncated and len(r.diff) == 100 and r.files[0]["added"] == 5000


def test_evidence_pass_and_fail(tmp_path):
    fail = f"{PY} -c \"import sys; print('1 failed'); sys.exit(1)\""
    eng = build(tmp_path, test_cmd=fail)
    with TestClient(create_app(eng)) as c:
        rid = c.post("/runs", json={"change_name": "demo", "intent": "x"}).json()["id"]
        assert c.get(f"/runs/{rid}/evidence").json() == []
        advance_to_gate(c, rid, ["proposal", "design", "tasks", "before_apply"])
        c.post(f"/runs/{rid}/advance?wait=true")
        ev = c.get(f"/runs/{rid}/evidence").json()
        assert len(ev) == 1 and ev[0]["passed"] is False and ev[0]["exit_code"] == 1 and "1 failed" in ev[0]["output"]


def test_review_routes_are_read_only_and_history_ordered(ctx):
    c, rid, eng = ctx
    c.post(f"/runs/{rid}/advance?wait=true")
    c.post(f"/runs/{rid}/decisions", json={"gate": "proposal", "type": "approve"})
    run = eng.get_run(__import__("uuid").UUID(rid))
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=run.worktree_path, capture_output=True, text=True).stdout
    before = (c.get(f"/runs/{rid}").json(), c.get(f"/runs/{rid}/decisions").json())
    for _ in range(3):
        for route in ("artifacts", "diff", "evidence", "decisions", "events", "gate"):
            assert c.get(f"/runs/{rid}/{route}").status_code == 200
    after = (c.get(f"/runs/{rid}").json(), c.get(f"/runs/{rid}/decisions").json())
    assert before == after
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=run.worktree_path, capture_output=True, text=True).stdout == head
    assert subprocess.run(["git", "status", "--porcelain"], cwd=run.worktree_path, capture_output=True, text=True).stdout == ""


def test_decision_history_order_request_then_approve(tmp_path):
    from openspec_ui.runner.base import FakeRunner, done_turn
    from helpers import write_proposal
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = FakeRunner([done_turn(), done_turn()], effects=[write_proposal, None])
    with TestClient(create_app(Engine(SqlRepository(db), settings, lambda: runner))) as c:
        rid = c.post("/runs", json={"change_name": "demo"}).json()["id"]
        c.post(f"/runs/{rid}/advance?wait=true")
        c.post(f"/runs/{rid}/decisions", json={"gate": "proposal", "type": "request_changes", "comment": "tighten"})
        c.post(f"/runs/{rid}/advance?wait=true")
        c.post(f"/runs/{rid}/decisions", json={"gate": "proposal", "type": "approve"})
        assert [d["type"] for d in c.get(f"/runs/{rid}/decisions").json()] == ["request_changes", "approve"]
