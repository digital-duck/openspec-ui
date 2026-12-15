import uuid

from openspec_ui.db.models import Decision, Event, Run, TestEvidence


def mk_run(repo, name="c"):
    return repo.add_run(Run(change_name=name, target_repo="/r", user_id="local", workspace_id="default"))


def test_run_roundtrip_and_update(repo):
    run = mk_run(repo)
    got = repo.get_run(run.id)
    assert got.change_name == "c" and got.created_at.tzinfo is not None
    got.state = "waiting_gate"
    got.pending_gate = "proposal"
    got.pending_question = {"q": "which?", "options": ["a", "b"]}
    saved = repo.save_run(got)
    again = repo.get_run(run.id)
    assert again.state == "waiting_gate" and again.pending_question["options"] == ["a", "b"]
    assert saved.updated_at >= run.created_at
    assert repo.get_run(uuid.uuid4()) is None


def test_list_runs_filters_by_workspace(repo):
    mk_run(repo, "a")
    repo.add_run(Run(change_name="b", target_repo="/r", user_id="u", workspace_id="other"))
    assert [r.change_name for r in repo.list_runs("default")] == ["a"]


def test_events_are_ordered_and_pageable(repo):
    run = mk_run(repo)
    for seq in (2, 0, 1):
        repo.add_event(
            Event(run_id=run.id, seq=seq, kind="message", payload={"n": seq}, user_id="local", workspace_id="default")
        )
    assert [e.seq for e in repo.list_events(run.id)] == [0, 1, 2]
    assert [e.seq for e in repo.list_events(run.id, after_seq=0)] == [1, 2]


def test_decisions_and_evidence_link(repo):
    run = mk_run(repo)
    ev = repo.add_test_evidence(
        TestEvidence(run_id=run.id, command="pytest", exit_code=1, output="1 failed", user_id="local", workspace_id="default")
    )
    repo.add_decision(
        Decision(run_id=run.id, gate="after_tests", type="approve", evidence_id=ev.id, user_id="local", workspace_id="default")
    )
    repo.add_decision(
        Decision(run_id=run.id, gate="proposal", type="approve", user_id="local", workspace_id="default")
    )
    ds = repo.list_decisions(run.id)
    assert len(ds) == 2
    linked = [d for d in ds if d.evidence_id][0]
    assert repo.get_test_evidence(linked.evidence_id).exit_code == 1
