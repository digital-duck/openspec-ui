"""Applying several in-progress changes one after another, through the HTTP API, with a scripted agent."""
import pytest

import chat_helpers as h


@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns, changes=("add-a", "add-b", "add-c"), **kw):
        w = h.World(tmp_path, turns, **kw)
        for name in changes:
            folder = w.base / "demo" / "openspec" / "changes" / name
            folder.mkdir(parents=True)
            (folder / "tasks.md").write_text("- [ ] one\n")
        w.http.post("/roadmap/refresh", json={"repo": "demo"})
        worlds.append(w)
        return w

    yield build
    for w in worlds:
        w.stop()


def done(view):
    return not view["running"] and view["queue"] and not view["queue"]["active"]


def states(view):
    return [i["state"] for i in view["queue"]["items"]]


def batch(w, *changes):
    return w.post("batch", changes=list(changes))


def applied(w):
    return [c.prompt.split("\n")[0] for c in w.agent.calls]


def test_the_changes_are_applied_in_order_one_at_a_time(make):
    w = make([h.say("a")], [h.say("b")], [h.say("c")])
    assert batch(w, "add-a", "add-b", "add-c").status_code == 202
    view = w.wait(done)
    assert states(view) == ["done"] * 3 and (view["queue"]["position"], view["queue"]["total"]) == (3, 3)
    assert applied(w) == [f"/openspec-apply-change add-{n} (store `demo`)" for n in "abc"]
    assert [c.prompt.split("\n")[-1] for c in w.agent.calls] == [
        f"[Console: the selected change is `add-{n}`; phase build]" for n in "abc"]


def test_each_change_gets_a_new_conversation_and_its_own_log_entries(make):
    w = make([h.say("a")], [h.say("b")])
    batch(w, "add-a", "add-b")
    w.wait(done)
    assert [c.session_id for c in w.agent.calls] == [None, None]
    turns = w.repo.chat_turns("default", "demo")
    assert sorted(t.change_name for t in turns) == ["add-a", "add-b"] and len({t.session_id for t in turns}) == 2


def test_nothing_else_starts_while_the_queue_runs(make):
    w = make([("ask", "Bash", {"command": "slow"})], [])
    batch(w, "add-a", "add-b")
    w.waiting()
    view = w.view()
    assert view["running"] and view["queue"]["position"] == 1 and states(view) == ["running", "waiting"]
    assert w.send("hi").status_code == 409 and w.post("new").status_code == 409 and batch(w, "add-c").status_code == 409
    w.post("answer", id=view["pending"][0]["id"], decision="once")
    assert states(w.wait(done)) == ["done", "done"]


def test_a_failed_turn_ends_the_queue(make, monkeypatch):
    w = make([h.say("a")], [h.say("b")], [h.say("c")])
    original = w.agent.run_turn
    n = {"turns": 0}

    async def run_turn(request, ask):
        n["turns"] += 1
        async for event in original(request, ask):
            if n["turns"] == 2 and event.kind.value == "finished":
                event.data["status"] = "error"
            yield event

    monkeypatch.setattr(w.agent, "run_turn", run_turn)
    batch(w, "add-a", "add-b", "add-c")
    view = w.wait(done)
    assert states(view) == ["done", "failed", "not_run"] and len(w.agent.calls) == 2
    assert "add-b" in view["queue"]["reason"] and (view["queue"]["position"], view["queue"]["total"]) == (2, 3)


def test_stop_ends_the_running_turn_and_the_rest(make):
    w = make([h.say("working"), ("ask", "Bash", {"command": "slow"})], [], [])
    batch(w, "add-a", "add-b", "add-c")
    w.waiting()
    assert w.post("stop").json() == {"stopping": True}
    view = w.wait(done)
    assert states(view) == ["stopped", "not_run", "not_run"] and len(w.agent.calls) == 1
    assert [e["data"].get("text") for e in view["events"] if e["kind"] == "message"] == ["working"]  # what was logged stays


def test_a_turn_that_cannot_start_ends_the_queue(make):
    problems = iter([None, "Claude Code is not signed in."])
    w = make([h.say("a")], [], sign_in=lambda: next(problems))
    batch(w, "add-a", "add-b")
    view = w.wait(done)
    assert states(view) == ["done", "failed"] and view["queue"]["reason"] == "Claude Code is not signed in."


def test_accept_all_stays_on_through_the_queue_and_destructive_calls_still_wait(make):
    w = make([("ask", "Bash", {"command": "ls"})], [("ask", "Bash", {"command": "rm -rf build"})])
    w.post("accept-all", on=True)
    batch(w, "add-a", "add-b")
    pending = w.waiting()
    assert pending["destructive"] and w.view()["accept_all"] and w.view()["queue"]["position"] == 2
    w.post("answer", id=pending["id"], decision="deny")
    assert states(w.wait(done)) == ["done", "done"]
    assert w.agent.replies[0].allow and not w.agent.replies[1].allow


def test_a_plain_new_conversation_still_turns_accept_all_off(make):
    w = make()
    w.post("accept-all", on=True)
    w.post("new")
    assert not w.view()["accept_all"]


@pytest.mark.parametrize("names, reason", [
    ([], "Tick at least one"),
    (["add-x"], "add-x"),  # complete, not in progress
    (["add-a", "nope"], "nope"),
])
def test_only_in_progress_changes_are_accepted(make, names, reason):
    w = make()
    r = batch(w, *names)
    assert r.status_code == 409 or r.status_code == 400 or r.status_code == 422
    assert reason in r.text and not w.agent.calls


def test_the_queue_is_dropped_by_a_restart(make):
    w = make([h.say("a")])
    batch(w, "add-a")
    w.wait(done)
    w.stop()
    w.start()
    assert w.view()["queue"] is None and not w.view()["running"]


# --- archiving several ready-to-archive changes

def with_complete(w, *names):
    """Ready-to-archive changes: every task ticked. `add-x` is one already."""
    for name in names:
        folder = w.base / "demo" / "openspec" / "changes" / name
        folder.mkdir(parents=True)
        (folder / "tasks.md").write_text("- [x] one\n")
    w.http.post("/roadmap/refresh", json={"repo": "demo"})


def archive(w, *changes, **kw):
    return w.post("batch", changes=list(changes), action="archive", **kw)


def prompts(w):
    return [c.prompt.split("\n")[0] for c in w.agent.calls]


def test_ready_to_archive_changes_are_archived_in_list_order_each_in_a_new_conversation(make):
    w = make([h.say("a")], [h.say("b")], [h.say("c")], changes=())
    with_complete(w, "add-a", "add-b")
    assert archive(w, "add-x", "add-a", "add-b").status_code == 202
    view = w.wait(done)
    assert states(view) == ["done"] * 3 and view["queue"]["action"] == "archive" and (view["queue"]["position"], view["queue"]["total"]) == (3, 3)
    assert prompts(w) == [f"/openspec-archive-change {n} (store `demo`)" for n in ("add-x", "add-a", "add-b")]
    assert [c.session_id for c in w.agent.calls] == [None] * 3
    assert sorted(t.change_name for t in w.repo.chat_turns("default", "demo")) == ["add-a", "add-b", "add-x"]


def test_a_prerequisite_is_archived_first_and_is_not_checked_for_being_done(make):
    w = make([h.say("b")], [h.say("a")], changes=())
    with_complete(w, "add-a", "add-b")
    (w.base / "demo" / "openspec" / "changes" / "add-a" / "tasks.md").write_text("Start after `add-b` is done.\n\n- [x] one\n")
    archive(w, "add-a", "add-b")
    assert states(w.wait(done)) == ["done", "done"]
    assert prompts(w)[0].startswith("/openspec-archive-change add-b")


def test_a_mixed_list_skips_the_changes_of_the_other_kind_and_counts_only_the_rest(make):
    w = make([h.say("x")], [h.say("a")], [h.say("b")])  # add-a, add-b, add-c are in progress; add-x is complete
    assert batch(w, "add-a", "add-x", "add-b").status_code == 202  # Apply skips the complete one
    view = w.wait(done)
    assert [(i["change"], i["state"]) for i in view["queue"]["items"]] == [("add-a", "done"), ("add-b", "done"), ("add-x", "skipped")]
    assert view["queue"]["items"][2]["reason"] == "ready to archive, not in progress" and (view["queue"]["position"], view["queue"]["total"]) == (2, 2)
    assert prompts(w) == [f"/openspec-apply-change add-{n} (store `demo`)" for n in "ab"]
    w.agent.calls.clear()
    assert archive(w, "add-c", "add-x", "add-a").status_code == 202  # Archive skips the in-progress ones; one match is a queue of one
    view = w.wait(lambda v: done(v) and v["queue"]["action"] == "archive")
    assert [(i["change"], i["state"]) for i in view["queue"]["items"]] == [("add-x", "done"), ("add-c", "skipped"), ("add-a", "skipped")]
    assert view["queue"]["items"][1]["reason"] == "in progress, not ready to archive" and prompts(w) == ["/openspec-archive-change add-x (store `demo`)"]


@pytest.mark.parametrize("names, reason", [
    (["add-a"], "None of the ticked changes is ready to archive"),
    (["add-a", "nope"], "nope"),
])
def test_an_archive_that_matches_nothing_or_names_an_unknown_change_is_refused(make, names, reason):
    w = make()
    r = archive(w, *names)
    assert r.status_code == 422 and reason in r.text and not w.agent.calls and w.view()["queue"] is None


def test_an_unknown_action_is_refused_and_no_action_still_applies(make):
    w = make([h.say("a")], [h.say("b")])
    r = w.post("batch", changes=["add-a", "add-b"], action="delete")
    assert r.status_code == 422 and "delete" in r.text and not w.agent.calls
    assert w.post("batch", changes=["add-a", "add-b"]).status_code == 202  # as before the action existed
    assert states(w.wait(done)) == ["done", "done"] and prompts(w)[0].startswith("/openspec-apply-change")


def test_a_failed_archive_ends_the_queue(make, monkeypatch):
    w = make([h.say("a")], [h.say("b")], [h.say("c")], changes=())
    with_complete(w, "add-a", "add-b")
    original = w.agent.run_turn
    n = {"turns": 0}

    async def run_turn(request, ask):
        n["turns"] += 1
        async for event in original(request, ask):
            if n["turns"] == 2 and event.kind.value == "finished":
                event.data["status"] = "error"
            yield event

    monkeypatch.setattr(w.agent, "run_turn", run_turn)
    archive(w, "add-x", "add-a", "add-b")
    view = w.wait(done)
    assert states(view) == ["done", "failed", "not_run"] and len(w.agent.calls) == 2 and "add-a" in view["queue"]["reason"]


def test_stop_ends_a_running_archive_and_the_rest(make):
    w = make([h.say("working"), ("ask", "Bash", {"command": "slow"})], [], changes=())
    with_complete(w, "add-a")
    archive(w, "add-x", "add-a")
    w.waiting()
    assert w.post("stop").json() == {"stopping": True}
    assert states(w.wait(done)) == ["stopped", "not_run"] and len(w.agent.calls) == 1


def test_an_archive_running_elsewhere_refuses_the_archive_queue(make):
    w = make([("ask", "Bash", {"command": "slow"})], [], changes=())
    with_complete(w, "add-a")
    assert w.send("/openspec-archive-change add-x (store `demo`)").status_code == 202
    w.waiting()
    r = archive(w, "add-a", "add-x")
    assert r.status_code == 409 and not w.view()["queue"]


# --- Sync Now: the archive's sync question answered ahead of time

def full_requests(w):
    return [c.prompt.split("\n[Console")[0] for c in w.agent.calls]


def test_sync_now_is_added_to_each_archive_of_a_batch_and_to_nothing_else(make):
    w = make([h.say("a")], [h.say("b")], [h.say("c")], changes=())
    with_complete(w, "add-a", "add-b")
    assert w.post("sync-now", on=True).json() == {"sync_now": True} and w.view()["sync_now"] is True
    archive(w, "add-x", "add-a", "add-b")
    assert states(w.wait(done)) == ["done"] * 3
    asked = full_requests(w)
    assert len(asked) == 3 and all("do not ask me whether to sync" in a for a in asked)
    assert [a.split("\n")[0] for a in asked] == [f"/openspec-archive-change {n} (store `demo`)" for n in ("add-x", "add-a", "add-b")]
    assert w.view()["accept_all"] is False  # a separate switch


def test_without_sync_now_the_archive_request_does_not_mention_syncing(make):
    w = make([h.say("a")], changes=())
    with_complete(w, "add-a")
    assert w.view()["sync_now"] is False
    archive(w, "add-a")
    w.wait(done)
    assert "sync" not in full_requests(w)[0].lower()


def test_sync_now_does_not_change_apply_and_does_not_answer_permissions(make):
    w = make([("ask", "Bash", {"command": "ls"})])
    w.post("sync-now", on=True)
    batch(w, "add-a")
    pending = w.waiting()  # Accept All is off, so the permission request waits
    assert pending and "sync" not in full_requests(w)[0].lower()
    w.post("answer", id=pending["id"], decision="deny")
    w.wait(done)


def test_sync_now_stays_on_through_the_queue_and_goes_off_with_a_new_conversation(make):
    w = make([h.say("a")], [h.say("b")], changes=())
    with_complete(w, "add-a", "add-b")
    w.post("sync-now", on=True)
    archive(w, "add-a", "add-b")
    w.wait(done)
    assert w.view()["sync_now"] is True
    w.post("new")
    assert w.view()["sync_now"] is False


def test_a_single_archive_click_carries_sync_now_too(make):
    w = make([h.say("a")], changes=())
    with_complete(w, "add-a")
    w.post("sync-now", on=True)
    assert w.post("action", action="archive", change="add-a").status_code in (200, 202)
    w.wait()
    assert "do not ask me whether to sync" in full_requests(w)[0]
    hint = next(a["hint"] for a in w.view(change="add-a")["actions"] if a["id"] == "archive")
    assert "do not ask me whether to sync" in hint
