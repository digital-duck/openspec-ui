"""Changes of a cloned repo side by side: conversations, blocks, warnings and the queue, through the HTTP API with real git."""
import asyncio
import threading
import time

import pytest
from sqlalchemy import create_engine, text

import chat_helpers as h
import git_repos as g
from clone_world import ASK, CloneWorld
from openspec_ui import worktrees as wt
from openspec_ui.chat import ChatBusy
from openspec_ui.db.models import ChatSession
from test_limits import service, settle


@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns, **kw):
        worlds.append(CloneWorld(tmp_path, turns, **kw))
        return worlds[-1]

    yield build
    for w in worlds:
        w.stop()


def reasons(view, kind="warning"):
    return [e["data"]["reason"] for e in view["events"] if e["kind"] == kind]


def texts(view):
    return [e["data"]["text"] for e in view["events"] if e["kind"] in ("user", "message")]


# --- the log

def test_the_open_conversation_is_looked_up_by_change_and_old_ones_are_still_found(repo):
    old = repo.add_chat(ChatSession(user_id="u", workspace_id="w", repo="demo"))
    new = repo.add_chat(ChatSession(user_id="u", workspace_id="w", repo="demo", change_name="add-a"))
    assert repo.open_chat("w", "demo").id == old.id and repo.open_chat("w", "demo", "add-a").id == new.id
    assert repo.open_chat("w", "demo", "add-b") is None


def test_the_migration_keeps_conversations_both_ways(tmp_path):
    from alembic import command

    from test_migrations import alembic_cfg

    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg, db = alembic_cfg(url), create_engine(url)
    command.upgrade(cfg, "0003")
    with db.begin() as c:
        c.execute(text("insert into chat_session (id, user_id, workspace_id, repo, closed, created_at, updated_at) "
                       "values ('00000000000000000000000000000001', 'u', 'w', 'demo', 0, '2026-01-01', '2026-01-01')"))
    command.upgrade(cfg, "head")
    with db.connect() as c:
        assert c.execute(text("select repo, change_name from chat_session")).all() == [("demo", None)]
    command.downgrade(cfg, "0003")
    with db.connect() as c:
        assert c.execute(text("select repo from chat_session")).all() == [("demo",)]


# --- where a turn runs

def test_a_change_is_worked_on_in_its_worktree_and_no_change_in_the_clone(make):
    w = make([h.say("a")], [h.say("again")], [h.say("repo")])
    (w.code / ".env").write_text("")
    assert w.view(change="add-a")["worktree"] is None
    w.send("go", change="add-a")
    view = w.finish("add-a")
    assert w.request().cwd == w.tree("add-a") and w.request().add_dirs == ((w.base / "demo").resolve(),)
    assert w.request().prompt.endswith("phase design; you are in its worktree, branch `openspec/add-a`]")
    assert view["branch"] == "openspec/add-a" and view["worktree"] == str(w.tree("add-a")) and "`.env`" in reasons(view)[0]
    w.send("more", change="add-a")
    view = w.finish("add-a")
    assert w.request().cwd == w.tree("add-a") and w.request().session_id == "fake-1" and len(reasons(view)) == 1
    w.send("look")
    view = w.finish()
    assert w.request().cwd == w.code and w.request().session_id is None and view["branch"] is None
    assert texts(view) == ["look", "repo"] and texts(w.view(change="add-a")) == ["go", "a", "more", "again"]


def test_an_own_folder_has_no_worktrees(tmp_path):
    w = h.World(tmp_path, [[h.say("one")], []])
    try:
        w.send("go", change="add-x")
        view = w.wait(change="add-x")
        assert w.agent.calls[0].cwd == w.base / "code" and view["branch"] is None and view["others"] == [] == view["warnings"]
        assert texts(w.view()) == ["go", "one"] and not (tmp_path / "wts").exists()
    finally:
        w.stop()


def test_a_planned_change_keeps_its_conversation_when_it_is_created(make):
    w = make([lambda cwd: w.change("add-new")])
    w.send("/openspec-propose add-new", change="add-new")
    assert texts(w.finish("add-new")) == ["/openspec-propose add-new"] and w.request().cwd == w.tree("add-new")


def test_an_archived_change_without_a_worktree_is_talked_about_in_the_clone(make):
    w = make([], [])
    w.archive("add-a")
    w.send("why", change="add-a")
    w.finish("add-a")
    assert w.request().cwd == w.code and not w.tree("add-a").exists()


def test_a_worktree_that_cannot_be_made_stops_the_turn_and_the_next_message_tries_again(make):
    w = make([h.say("never")], [h.say("ok")])
    w.tree("add-a").mkdir(parents=True)
    (w.tree("add-a") / "x").write_text("")
    assert w.send("go", change="add-a").status_code == 202
    view = w.finish("add-a")
    assert "could not be made" in reasons(view, "error")[0] and view["events"][-1]["data"]["status"] == "error"
    assert not w.agents[0].calls
    (w.tree("add-a") / "x").unlink()
    w.send("go", change="add-a")
    w.finish("add-a")
    assert w.request().cwd == w.tree("add-a")


def test_a_remote_that_cannot_be_reached_is_told_and_the_turn_runs(make):
    w = make([h.say("ok")])
    (w.tmp / "code.git").rename(w.tmp / "gone")
    w.send("go", change="add-a")
    view = w.finish("add-a")
    assert "could not be updated" in reasons(view)[0] and "ok" in texts(view)


def test_stop_while_the_worktree_is_being_made(make, monkeypatch):
    w = make([h.say("never")])
    held, real = threading.Event(), wt.ensure
    monkeypatch.setattr(wt, "ensure", lambda *a: held.wait(10) and real(*a))
    w.send("go", change="add-a")
    assert w.post("stop", change="add-a").json() == {"stopping": True}
    held.set()
    assert w.finish("add-a")["events"][-1]["data"]["status"] == "stopped" and not w.agents[0].calls


# --- side by side

def test_two_changes_run_at_once_and_the_same_one_does_not(make):
    w = make([ASK], [ASK], [ASK])
    w.send("a", change="add-a")
    w.send("b", change="add-b")
    first, second = w.pending("add-a"), w.pending("add-b")
    assert {a.calls[0].cwd for a in w.agents} == {w.tree("add-a"), w.tree("add-b")}
    r = w.send("again", change="add-a")
    assert r.status_code == 409 and "'add-a'" in r.text
    assert w.view(change="add-c")["others"] == [{"change": c, "running": True, "waiting": True} for c in ("add-a", "add-b")]
    assert [o["change"] for o in w.view(change="add-a")["others"]] == ["add-b"]
    assert w.send("c", change="add-c").status_code == 202  # the third; the limit is 3
    w.pending("add-c")
    r = w.send("repo")
    assert r.status_code == 409 and "limit is 3" in r.text and "'demo' change 'add-a' (waiting for an answer)" in r.text
    w.post("answer", id=second["id"], decision="deny")
    w.finish("add-b")
    assert w.view(change="add-a")["pending"][0]["id"] == first["id"]
    assert w.send("repo").status_code == 202


def test_each_action_is_about_one_conversation(make):
    w = make([h.say("a")], [ASK], [("ask", "Bash", {"command": "ls"})])
    w.send("one", change="add-a")
    w.finish("add-a")
    w.send("two", change="add-b")
    waiting = w.pending("add-b")
    w.post("accept-all", on=True, change="add-a")
    assert w.view(change="add-a")["accept_all"] and not w.view(change="add-b")["accept_all"] and not w.view()["accept_all"]
    assert w.view(change="add-b")["pending"][0]["id"] == waiting["id"]
    for change in ("add-a", None):  # idle ones: nothing to stop, and the one beside it goes on
        assert w.post("stop", change=change).json() == {"stopping": False}
    assert w.post("new", change="add-a").status_code == 200 and w.post("new", change="add-b").status_code == 409
    assert w.view(change="add-a")["events"] == [] and not w.view(change="add-a")["accept_all"]
    assert w.view(change="add-b")["running"]
    assert w.post("stop", change="add-b").json() == {"stopping": True}
    assert w.finish("add-b")["events"][-1]["data"]["status"] == "stopped"


def test_a_change_goes_on_after_a_restart(make):
    w = make([h.say("a")], [h.say("b")], [h.say("more")])
    for change in ("add-a", "add-b"):
        w.send(f"start {change}", change=change)
        w.finish(change)
    w.stop()
    w.start()
    assert texts(w.view(change="add-a")) == ["start add-a", "a"] and w.view()["events"] == []
    w.send("go on", change="add-a")
    w.finish("add-a")
    assert w.request().session_id == "fake-1" and w.request().cwd == w.tree("add-a")


def test_turns_that_end_together_refresh_the_roadmap_one_after_the_other(make, monkeypatch):
    w = make([ASK], [ASK])
    inside, most, tool = [], [], w.chat.roadmaps
    real = tool._graph_store

    def slow(repo, *args):
        if args:  # only asking where the file is
            return real(repo, *args)
        inside.append(1)
        most.append(len(inside))
        time.sleep(0.2)
        try:
            return real(repo, *args)
        finally:
            inside.pop()

    monkeypatch.setattr(tool, "_graph_store", slow)
    for change in ("add-a", "add-b"):
        w.send("go", change=change)
    asked = [w.pending(c)["id"] for c in ("add-a", "add-b")]
    for ask_id in asked:
        w.post("answer", id=ask_id, decision="once")
    for change in ("add-a", "add-b"):
        assert not [r for r in reasons(w.finish(change)) if "refreshed" in r]
    assert most == [1, 1]


# --- archive

def test_one_archive_at_a_time_in_a_repo(make):
    w = make([ASK], [], [])
    w.post("action", action="archive", change="add-a")
    item = w.pending("add-a")
    r = w.post("action", action="archive", change="add-b")
    assert r.status_code == 409 and "'add-a' is being archived" in r.text
    assert w.send("anything else", change="add-b").status_code == 202
    w.finish("add-b")
    w.post("answer", id=item["id"], decision="once")
    w.finish("add-a")
    assert w.post("action", action="archive", change="add-b").status_code == 202


def test_an_archive_in_another_repo_is_not_in_the_way(tmp_path):
    async def go():
        folders = {n: tmp_path / "code" / n for n in "ab"}
        for f in folders.values():
            f.mkdir(parents=True)
        chat, _ = service(tmp_path, folders)
        await chat.send("a", "/openspec-archive-change x")
        await settle()
        await chat.send("b", "/openspec-archive-change x")
        with pytest.raises(ChatBusy):
            await chat.send("a", "/openspec-archive-change y")
        await chat.shutdown()

    asyncio.run(go())


# --- warnings

def test_the_same_spec_is_warned_about_before_any_code_and_blocks_nothing(make):
    w = make([])
    w.change("add-a", spec="agent-console")
    w.change("add-b", spec="agent-console")
    w.change("add-c", spec="other")
    assert w.view(change="add-a")["warnings"] == ["`add-b` also modifies the spec `agent-console`."]
    assert w.view(change="add-b")["warnings"] == ["`add-a` also modifies the spec `agent-console`."]
    assert w.view(change="add-c")["warnings"] == [] == w.view()["warnings"]
    assert w.post("action", action="apply", change="add-a").status_code == 202
    w.finish("add-a")


def test_the_same_file_is_warned_about_when_the_turn_ends_and_polling_runs_no_git(make, monkeypatch):
    w = make([lambda cwd: (cwd / "api.py").write_text("a")], [lambda cwd: g.commit(cwd, "api.py", "b")])
    w.send("go", change="add-a")
    assert w.finish("add-a")["warnings"] == []
    w.send("go", change="add-b")
    assert w.finish("add-b")["warnings"] == ["`add-a` also changed `api.py`."]
    assert w.view(change="add-a")["warnings"] == ["`add-b` also changed `api.py`."]
    ran, real = [], wt._run
    monkeypatch.setattr(wt, "_run", lambda argv, *a, **k: ran.append(argv) or real(argv, *a, **k))
    for _ in range(3):
        w.view(change="add-a")
    assert ran == []
    w.stop()
    w.start()
    assert w.view(change="add-a")["warnings"] == ["`add-b` also changed `api.py`."] and ran  # looked up once more
    ran.clear()
    w.view(change="add-a")
    assert ran == []


# --- the queue

def batch(w, *changes, change=None):
    return w.post("batch", changes=list(changes), change=change)


def ended(w):
    view = w.wait(lambda v: v["queue"] and not v["queue"]["active"])
    return [(i["change"], i["state"], i.get("reason")) for i in view["queue"]["items"]]


def test_a_queue_leaves_other_changes_free(make):
    w = make([ASK], [h.say("c")], [h.say("b")])
    assert batch(w, "add-a", "add-b").status_code == 202
    item = w.pending("add-a")
    assert w.send("go", change="add-c").status_code == 202
    assert "c" in texts(w.finish("add-c"))
    r = w.send("go", change="add-b")
    assert r.status_code == 409 and "queue" in r.text and "'add-b'" in r.text and w.view(change="add-b")["running"]
    assert batch(w, "add-c").status_code == 409 and not w.view(change="add-c")["running"]
    w.post("answer", id=item["id"], decision="once")
    assert [s for _, s, _ in ended(w)] == ["done", "done"]
    assert [a.calls[0].cwd.name for a in w.agents] == ["add-a", "add-c", "add-b"]


def test_a_queue_does_not_start_while_one_of_its_changes_is_busy(make):
    w = make([ASK])
    w.send("go", change="add-b")
    w.pending("add-b")
    r = batch(w, "add-a", "add-b")
    assert r.status_code == 409 and "'add-b'" in r.text and w.view()["queue"] is None and len(w.agents) == 1


def test_stop_on_a_waiting_change_stops_the_queue_and_on_another_does_not(make):
    w = make([ASK], [ASK])
    batch(w, "add-a", "add-b")
    w.pending("add-a")
    w.send("go", change="add-c")
    w.pending("add-c")
    w.post("stop", change="add-c")
    w.finish("add-c")
    assert w.view()["queue"]["active"]
    w.post("stop", change="add-b")
    assert [s for _, s, _ in ended(w)] == ["stopped", "not_run"]


def test_accept_all_goes_with_the_queue_until_it_is_turned_off(make):
    ls = ("ask", "Bash", {"command": "ls"})
    w = make([ls, ("ask", "Bash", {"command": "rm x"})], [ls])
    w.post("accept-all", on=True, change="add-c")
    batch(w, "add-a", "add-b", change="add-c")
    item = w.pending("add-a")
    assert item["destructive"]  # `ls` went through
    w.post("accept-all", on=False, change="add-a")
    w.post("answer", id=item["id"], decision="deny")
    w.post("answer", id=w.pending("add-b")["id"], decision="deny")
    ended(w)
    assert [r.allow for r in w.agents[0].replies] == [True, False] and not w.agents[1].replies[0].allow


@pytest.mark.parametrize("github, state, reason", [
    ("merged", "done", None), ("open", "skipped", "not merged yet"), ("down", "skipped", "could not be confirmed")])
def test_a_prerequisite_must_be_merged(make, monkeypatch, github, state, reason):
    w = make([lambda cwd: g.commit(cwd, "b.py")], [])
    w.send("build", change="add-b")
    w.finish("add-b")
    tip = g.git(w.tree("add-b"), "rev-parse", "HEAD")
    g.fake_gh(w.tmp / "bin", monkeypatch, [tip] if github == "merged" else [], "offline" if github == "down" else "")
    w.change("add-b", "- [x] one\n")
    w.change("add-a", "Start after `add-b` is done.\n\n- [ ] one\n")
    w.refresh()
    batch(w, "add-a")
    [(_, got, why)] = ended(w)
    assert got == state and (why is None if reason is None else "`add-b`" in why and reason in why)


def test_a_prerequisite_finished_in_the_same_queue_is_not_merged_yet(make, monkeypatch):
    w = make([lambda cwd: w.change("add-b", "- [x] one\n")], [])
    g.fake_gh(w.tmp / "bin", monkeypatch)
    w.change("add-a", "Start after `add-b` is done.\n\n- [ ] one\n")
    w.refresh()
    batch(w, "add-a", "add-b")
    got = ended(w)
    assert [(c, s) for c, s, _ in got] == [("add-b", "done"), ("add-a", "skipped")] and "not merged yet" in got[1][2]


# --- removal

def built(w, change="add-a"):
    w.send("build", change=change)
    w.finish(change)
    return g.git(w.tree(change), "rev-parse", "HEAD")


def check(w, change="add-a"):
    return w.http.get("/worktree/check", params={"repo": "demo", "change": change})


def remove(w, seen=(), change="add-a"):
    return w.http.post("/worktree/remove", json={"repo": "demo", "change": change, "seen": list(seen)})


def test_a_worktree_is_removed_after_merge_and_archive(make, monkeypatch):
    w = make([lambda cwd: g.commit(cwd, "a.py"), lambda cwd: (cwd / ".env").write_text("")], [], [])
    g.fake_gh(w.tmp / "bin", monkeypatch, [built(w)])
    assert check(w).status_code == 422 and "not archived" in check(w).text and remove(w).status_code == 422
    w.archive("add-a")
    assert w.http.get("/roadmap/document", params={"repo": "demo", "kind": "change", "name": "add-a"}).json()["worktree"]
    found = check(w).json()
    assert found["allowed"] and found["lost"] == [".env"]
    assert remove(w).status_code == 422 and w.tree("add-a").exists()  # not told about .env
    assert remove(w, [".env"]).json() == {"removed": True} and not w.tree("add-a").exists()
    assert w.http.get("/roadmap/document", params={"repo": "demo", "kind": "change", "name": "add-a"}).json()["worktree"] is None
    w.send("later", change="add-a")
    w.finish("add-a")
    assert w.request().cwd == w.code and w.request().session_id is None  # the old session belonged to the folder


def test_a_worktree_with_a_running_turn_or_unmerged_work_is_kept(make, monkeypatch):
    w = make([lambda cwd: g.commit(cwd, "a.py")], [ASK])
    built(w)
    g.fake_gh(w.tmp / "bin", monkeypatch)
    w.archive("add-a")
    found = check(w).json()
    assert not found["allowed"] and "no merged pull request" in found["reason"] and len(found["by_hand"]) == 2
    w.send("go", change="add-a")
    w.pending("add-a")
    assert check(w).status_code == 409 and remove(w).status_code == 409 and w.tree("add-a").exists()


def test_an_own_folder_has_nothing_to_remove(tmp_path):
    w = h.World(tmp_path)
    try:
        assert check(w, "add-x").status_code == 422 and remove(w, change="add-x").status_code == 422
    finally:
        w.stop()
