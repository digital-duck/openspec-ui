import asyncio

from sqlmodel import SQLModel

from helpers import make_target_repo, settings_for
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.demo import DemoRunner
from openspec_ui.engine import Engine


def test_demo_agent_walks_all_gates_with_a_question_and_a_revision(tmp_path):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = DemoRunner()
    eng = Engine(SqlRepository(db), settings, lambda: runner)
    r = eng.create_run("demo-flow", "make a demo")
    r = asyncio.run(eng.advance(r.id))
    assert r.state == "waiting_answer" and r.pending_question["options"] == ["unit", "manual"]
    eng.answer_question(r.id, "manual")
    gates = []
    r = asyncio.run(eng.advance(r.id))
    eng.submit_decision(r.id, "proposal", "request_changes", "mention rollout")
    while True:
        r = asyncio.run(eng.advance(r.id))
        if r.state == "done":
            break
        gates.append(r.pending_gate)
        eng.submit_decision(r.id, r.pending_gate, "approve")
    assert gates == ["proposal", "design", "tasks", "before_apply", "after_tests"]
    proposal = (tmp_path / "wts").glob("demo-flow-*/openspec/changes/demo-flow/proposal.md")
    text = next(iter(proposal)).read_text()
    assert "mention rollout" in text and "manual" in text
