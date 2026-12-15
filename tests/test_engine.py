import asyncio

import pytest
from sqlmodel import SQLModel

from helpers import PY, happy_runner, make_target_repo, msg, settings_for, write_code, write_design, write_proposal
from openspec_ui.db import models  # noqa: F401
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine, GateError
from openspec_ui.runner.base import FakeRunner, done_turn, question_turn


def build(tmp_path, runner, test_cmd=None, repo_db=None):
    repo_dir = make_target_repo(tmp_path) if repo_db is None else repo_db[0]
    settings = settings_for(tmp_path, repo_dir, test_cmd)
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    repo = SqlRepository(db)
    return Engine(repo, settings, lambda: runner), repo, settings


def run(coro):
    return asyncio.run(coro)


def drive_to_before_apply(eng, rid):
    for gate in ("proposal", "design", "tasks"):
        run(eng.advance(rid))
        assert eng.get_run(rid).pending_gate == gate
        eng.submit_decision(rid, gate, "approve")


def test_run_pauses_at_proposal_gate_and_blocks(tmp_path):
    runner = happy_runner()
    eng, repo, _ = build(tmp_path, runner)
    r = eng.create_run("demo", "add a thing")
    r = run(eng.advance(r.id))
    assert (r.state, r.pending_gate) == ("waiting_gate", "proposal")
    assert len(runner.calls) == 1 and "add a thing" in runner.calls[0]["prompt"]
    with pytest.raises(GateError):  # no further agent work until a decision exists
        run(eng.advance(r.id))
    assert len(runner.calls) == 1


def test_full_happy_path_through_all_five_gates(tmp_path):
    runner = happy_runner()
    eng, repo, _ = build(tmp_path, runner)
    r = eng.create_run("demo", "x")
    gates = []
    while True:
        r = run(eng.advance(r.id))
        if r.state == "done":
            break
        assert r.state == "waiting_gate"
        gates.append(r.pending_gate)
        eng.submit_decision(r.id, r.pending_gate, "approve")
    assert gates == ["proposal", "design", "tasks", "before_apply", "after_tests"]
    assert len(runner.calls) == 4  # before_apply is a checkpoint with no agent turn
    assert [d.gate for d in repo.list_decisions(r.id)] == gates


def test_gates_cannot_be_skipped(tmp_path):
    eng, _, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    run(eng.advance(r.id))
    with pytest.raises(GateError, match="proposal"):
        eng.start_stage(r.id, "apply")
    eng.submit_decision(r.id, "proposal", "approve")
    with pytest.raises(GateError, match="design"):
        eng.start_stage(r.id, "apply")
    eng.start_stage(r.id, "design")  # next stage is allowed


def test_decision_validation(tmp_path):
    eng, _, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    with pytest.raises(GateError):  # not waiting yet
        eng.submit_decision(r.id, "proposal", "approve")
    run(eng.advance(r.id))
    with pytest.raises(GateError):  # wrong gate
        eng.submit_decision(r.id, "design", "approve")
    with pytest.raises(GateError):  # request_changes needs a comment
        eng.submit_decision(r.id, "proposal", "request_changes", "   ")
    with pytest.raises(GateError):  # answers are not gate decisions
        eng.submit_decision(r.id, "proposal", "answer", "x")
    assert eng.get_run(r.id).pending_gate == "proposal"  # still open after every rejection


def test_decision_carries_identity_and_utc_time(tmp_path):
    eng, _, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    run(eng.advance(r.id))
    d = eng.submit_decision(r.id, "proposal", "approve", user_id="wen")
    assert d.user_id == "wen" and d.created_at.utcoffset().total_seconds() == 0


def test_request_changes_reruns_stage_with_feedback_and_reopens_gate(tmp_path):
    runner = FakeRunner(
        [done_turn(msg("v1")), done_turn(msg("v2"))],
        effects=[write_proposal, lambda w: (w / "openspec/changes/demo/proposal.md").write_text("# Proposal v2\n")],
    )
    eng, repo, _ = build(tmp_path, runner)
    r = eng.create_run("demo", "x")
    run(eng.advance(r.id))
    eng.submit_decision(r.id, "proposal", "request_changes", "narrow the scope")
    r = run(eng.advance(r.id))
    assert (r.state, r.pending_gate) == ("waiting_gate", "proposal")
    assert "narrow the scope" in runner.calls[1]["prompt"]
    eng.submit_decision(r.id, "proposal", "approve")
    assert [d.type for d in repo.list_decisions(r.id)] == ["request_changes", "approve"]


def test_agent_question_pauses_then_resumes_same_session(tmp_path):
    runner = FakeRunner(
        [question_turn("which db?", ["sqlite", "pg"]), done_turn(msg("ok"))],
        effects=[None, write_proposal],
        session_id="sess-1",
    )
    eng, repo, _ = build(tmp_path, runner)
    r = eng.create_run("demo", "x")
    r = run(eng.advance(r.id))
    assert r.state == "waiting_answer" and r.pending_question["options"] == ["sqlite", "pg"]
    with pytest.raises(GateError):
        run(eng.advance(r.id))  # cannot continue without an answer
    with pytest.raises(GateError):
        eng.answer_question(r.id, "  ")
    eng.answer_question(r.id, "sqlite")
    r = run(eng.advance(r.id))
    assert runner.calls[1]["prompt"] == "sqlite" and runner.calls[1]["session_id"] == "sess-1"
    assert (r.state, r.pending_gate) == ("waiting_gate", "proposal")
    assert [d.type for d in repo.list_decisions(r.id)] == ["answer"]


def test_missing_artifacts_fail_the_run(tmp_path):
    eng, repo, _ = build(tmp_path, FakeRunner([done_turn()]))  # agent says done but wrote nothing
    r = eng.create_run("demo", "x")
    r = run(eng.advance(r.id))
    assert r.state == "failed"
    assert any("missing" in e.payload.get("reason", "") for e in repo.list_events(r.id))


def test_restart_while_waiting_keeps_gate(tmp_path):
    eng, repo, settings = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    drive = [run(eng.advance(r.id))]
    eng.submit_decision(r.id, "proposal", "approve")
    run(eng.advance(r.id))
    assert eng.get_run(r.id).pending_gate == "design"

    # "restart": brand-new engine over the same database and worktrees
    runner2 = FakeRunner([])
    eng2 = Engine(SqlRepository(make_engine(settings)), settings, lambda: runner2)
    assert eng2.recover() == []
    again = eng2.get_run(r.id)
    assert (again.state, again.pending_gate) == ("waiting_gate", "design")
    eng2.submit_decision(r.id, "design", "approve")  # accepts a decision
    assert not runner2.calls


def test_restart_marks_interrupted_run_failed_and_allows_retry(tmp_path):
    eng, repo, settings = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    r.state = "running"
    repo.save_run(r)
    fixed = Engine(repo, settings, lambda: FakeRunner([])).recover()
    assert [x.state for x in fixed] == ["failed"]
    assert any("restart" in e.payload["reason"] for e in repo.list_events(r.id))


def test_failing_tests_open_gate_with_evidence_and_decision_links_it(tmp_path):
    runner = happy_runner()
    fail_cmd = f"{PY} -c \"import sys; print('1 failed'); sys.exit(1)\""
    eng, repo, _ = build(tmp_path, runner, test_cmd=fail_cmd)
    r = eng.create_run("demo", "x")
    drive_to_before_apply(eng, r.id)
    run(eng.advance(r.id)); eng.submit_decision(r.id, "before_apply", "approve")
    r = run(eng.advance(r.id))
    assert (r.state, r.pending_gate) == ("waiting_gate", "after_tests")
    ev = repo.list_test_evidence(r.id)
    assert ev[0].exit_code == 1 and "1 failed" in ev[0].output
    d = eng.submit_decision(r.id, "after_tests", "approve")
    assert d.evidence_id == ev[0].id


def test_events_persisted_in_order_with_stage_and_sha(tmp_path):
    eng, repo, _ = build(tmp_path, happy_runner())
    r = eng.create_run("demo", "x")
    run(eng.advance(r.id))
    evs = repo.list_events(r.id)
    assert [e.seq for e in evs] == list(range(len(evs)))
    assert {e.stage for e in evs} == {"proposal"}
    assert all(e.commit_sha and len(e.commit_sha) == 40 for e in evs)
    assert [e.kind for e in evs][-2:] == ["finished", "commit"]


def test_cancel_marks_run_cancelled_and_keeps_events(tmp_path):
    class Slow:
        def __init__(self): self.stop = asyncio.Event(); self.cancelled = False
        async def run_turn(self, workdir, prompt, *, session_id=None):
            from openspec_ui.runner.events import AgentEvent, EventKind
            yield AgentEvent(EventKind.MESSAGE, {"text": "working"})
            await self.stop.wait()
            yield AgentEvent(EventKind.FINISHED, {"status": "cancelled", "session_id": "s"})
        async def cancel(self): self.cancelled = True; self.stop.set()

    slow = Slow()
    eng, repo, _ = build(tmp_path, slow)
    r = eng.create_run("demo", "x")

    async def go():
        task = asyncio.create_task(eng.advance(r.id))
        for _ in range(100):
            await asyncio.sleep(0.02)
            if eng.get_run(r.id).state == "running" and repo.list_events(r.id):
                break
        await eng.cancel(r.id)
        return await task

    r2 = run(go())
    assert slow.cancelled and r2.state == "cancelled"
    assert repo.list_events(r.id)[0].payload["text"] == "working"
