"""The Console chat through the HTTP API, with a scripted agent."""
from pathlib import Path

import pytest

import chat_helpers as h
from openspec_ui.chat import ChatService, sign_in_problem
from openspec_ui.config import load_settings
from openspec_ui.roadmap import RoadmapTool


@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns, **kw):
        worlds.append(h.World(tmp_path, turns, **kw))
        return worlds[-1]

    yield build
    for w in worlds:
        w.stop()


def test_a_turn_is_logged_in_order_with_its_cost(make):
    w = make([h.say("one"), h.say("two"), h.usage(input_tokens=3, output_tokens=4, cache_read_input_tokens=5, cache_creation_input_tokens=6)])
    assert w.send("hi", change="add-x").status_code == 202
    view = w.wait()
    assert h.kinds(view) == ["user", "message", "message", "finished"]
    assert [e["seq"] for e in view["events"]] == [0, 1, 2, 3]
    assert view["events"][0]["data"] == {"text": "hi", "change": "add-x", "phase": "archive"}  # its only task is done
    stored = w.repo.chat_events(w.repo.open_chat("default", "demo").id)
    assert all((e.repo, e.user_id, e.workspace_id) == ("demo", "local", "default") and e.created_at.tzinfo for e in stored)
    turn = w.repo.chat_turns("default", "demo")[0]
    assert (turn.change_name, turn.phase, turn.runner, turn.status) == ("add-x", "archive", "fake", "done")
    assert (turn.input_tokens, turn.output_tokens, turn.cache_read_tokens, turn.cache_write_tokens) == (3, 4, 5, 6)
    assert turn.duration_ms >= 0


def test_missing_usage_is_stored_empty(make):
    w = make([h.say("x")])
    w.send()
    w.wait()
    turn = w.repo.chat_turns("default", "demo")[0]
    assert (turn.input_tokens, turn.output_tokens, turn.cache_read_tokens, turn.change_name) == (None, None, None, None)


def test_the_agent_gets_the_code_folder_the_store_and_the_context(make):
    w = make([], [])
    w.send("look", change="add-x")
    w.wait()
    first = w.agent.calls[0]
    assert first.cwd == w.base / "code" and first.add_dirs == (w.base / "demo",) and first.session_id is None
    assert first.prompt == "look\n\n[Console: the selected change is `add-x`; phase archive]"
    w.send("more")
    w.wait()
    assert w.agent.calls[1].session_id == "fake-1" and "no change is selected; phase explore" in w.agent.calls[1].prompt


def test_the_conversation_survives_a_restart_and_can_be_started_anew(make):
    w = make([h.say("first")], [], [])
    w.send()
    w.wait()
    w.stop()
    w.start()
    assert h.kinds(w.view())[:2] == ["user", "message"]
    w.send("again")
    view = w.wait()
    assert w.agent.calls[1].session_id == "fake-1" and view["events"][-1]["seq"] == 4
    assert w.post("new").json() == {"new": True}
    assert w.view()["events"] == [] and w.view()["session"] is None
    w.send("fresh")
    w.wait()
    assert w.agent.calls[2].session_id is None


def test_one_turn_per_repo_and_stop(make):
    w = make([h.say("working"), ("ask", "Bash", {"command": "slow"}), h.say("never")])
    w.send()
    w.waiting()
    assert w.send("second").status_code == 409 and w.post("new").status_code == 409
    assert w.post("stop").json() == {"stopping": True}
    view = w.wait()
    assert view["events"][-1]["data"]["status"] == "stopped" and not view["pending"]
    assert [e["data"].get("text") for e in view["events"] if e["kind"] in ("user", "message")] == ["hello", "working"]
    assert [e["data"]["why"] for e in view["events"] if e["kind"] == "permission_answer"] == ["the turn was stopped"]
    assert w.post("stop").json() == {"stopping": False} and len(w.agent.calls) == 1


@pytest.mark.parametrize("decision, allowed", [("once", True), ("deny", False), ("session", True)])
def test_permission_answers(make, decision, allowed):
    step = ("ask", "Bash", {"command": "pytest -q"})
    w = make([step, step, ("ask", "Bash", {"command": "rm x"})])
    w.send()
    item = w.waiting()
    assert item["kind"] == "permission" and item["tool"] == "Bash" and item["input"] == {"command": "pytest -q"}
    assert not w.agent.replies  # nothing runs unanswered
    assert w.post("answer", id=item["id"], decision=decision).status_code == 200
    assert w.post("answer", id=item["id"], decision="once").status_code == 422
    if decision != "session":  # asked again for the same command
        second = w.waiting()
        assert second["id"] != item["id"] and second["input"] == item["input"]
        w.post("answer", id=second["id"], decision=decision)
    other = w.waiting()
    assert other["input"] == {"command": "rm x"}  # "for the session" covers that command only
    w.post("answer", id=other["id"], decision="deny")
    view = w.wait()
    assert [r.allow for r in w.agent.replies] == [allowed, allowed, False]
    assert [e["data"]["decision"] for e in view["events"] if e["kind"] == "permission_answer"][1] == decision


def test_allow_for_session_ends_with_the_conversation_and_a_restart(make):
    step = ("ask", "Write", {"file_path": "/a", "content": "1"})
    w = make([step], [("ask", "Write", {"file_path": "/a", "content": "2"})], [step], [step])
    w.send()
    w.post("answer", id=w.waiting()["id"], decision="session")
    w.wait()
    w.send()
    w.wait()
    assert [r.allow for r in w.agent.replies] == [True, True]  # same file, no second question
    w.post("new")
    w.send()
    w.post("answer", id=w.waiting()["id"], decision="session")
    w.wait()
    w.stop()
    w.start()
    w.send()
    assert w.waiting()["tool"] == "Write"


def test_a_question(make):
    inp = {"questions": [{"question": "Which store?", "options": [{"label": "SQLite"}, {"label": "Files"}]}]}
    w = make([("ask", "AskUserQuestion", inp)])
    w.send()
    item = w.waiting()
    assert item["kind"] == "question" and item["questions"] == inp["questions"]
    assert w.post("answer", id=item["id"], answers={}).status_code == 422
    assert w.post("answer", id=item["id"], answers={"Which store?": "Files"}).status_code == 200
    view = w.wait()
    assert w.agent.replies[0].updated_input == {**inp, "answers": {"Which store?": "Files"}}
    assert "question" in h.kinds(view) and "answer" in h.kinds(view)


def test_a_restart_denies_what_was_waiting(make):
    w = make([("ask", "Bash", {"command": "x"})])
    w.send()
    w.waiting()
    w.stop()  # shutting the engine down
    assert [r.allow for r in w.agent.replies] == [False]
    w.start()
    view = w.view()
    assert not view["pending"] and not view["running"] and view["events"][-1]["data"]["status"] == "stopped"


def test_the_view_is_refreshed_after_a_turn(make):
    def tick(cwd):
        (cwd.parent / "demo" / "openspec" / "changes" / "add-x" / "tasks.md").write_text("- [x] one\n- [x] two\n")

    w = make([tick])
    w.send()
    w.wait()
    changes = w.http.get("/roadmap", params={"repo": "demo"}).json()["roadmap"]["changes"]
    assert changes[0]["tasks"] == {"done": 2, "total": 2}


def test_applying_moves_the_change_to_build(make):
    w = make([])
    (w.base / "demo" / "openspec" / "changes" / "add-x" / "tasks.md").write_text("- [ ] one\n")
    assert w.view(change="add-x")["phase"] == "design"
    w.send("/openspec-apply-change add-x", change="add-x")
    assert w.wait(change="add-x")["phase"] == "build"
    assert w.repo.chat_turns("default", "demo")[0].phase == "build"


def test_a_failing_log_write_warns_and_the_turn_goes_on(make, monkeypatch):
    w = make([h.say("still here")])
    monkeypatch.setattr(w.repo, "add_chat_event", lambda event: (_ for _ in ()).throw(OSError("disk full")))
    w.send()
    view = w.wait()
    assert h.kinds(view) == ["user", "message", "finished"] and "could not be saved" in view["warning"]


@pytest.mark.parametrize("repo, reason", [("nocode", "graph-store register"), ("nope", "not a registered repo"),
                                          ("/tmp", "not a registered repo")])
def test_no_turn_without_a_registered_repo_and_its_code(make, repo, reason):
    w = make()
    r = w.send(repo=repo)
    assert r.status_code == 422 and reason in r.json()["detail"] and not w.agent.calls


def test_no_turn_when_not_signed_in_or_the_message_is_empty(make):
    w = make(sign_in=lambda: "Claude Code is not signed in. Run `claude`.")
    r = w.send()
    assert r.status_code == 422 and "not signed in" in r.json()["detail"] and not w.agent.calls
    assert w.send("   ").status_code == 422 and not w.view()["running"] and w.view()["events"] == []


def test_sign_in_check(tmp_path, monkeypatch):
    def claude(body):
        path = tmp_path / "claude"
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return str(path)

    assert sign_in_problem(claude("echo '{\"loggedIn\": true}'")) is None
    assert "not signed in" in sign_in_problem(claude("echo '{\"loggedIn\": false}'; exit 1"))
    assert "cannot check" in sign_in_problem(claude("echo nonsense"))
    assert "not on the engine's PATH" in sign_in_problem(str(tmp_path / "absent"))


@pytest.mark.parametrize("headers", [{"host": "evil.example:8000"}, {"host": "127.0.0.1.evil.example"},
                                     {"host": "127.0.0.1:8000", "origin": "https://evil.example"}])
def test_only_this_machine_is_served(make, headers):
    w = make()
    for r in (w.http.get("/chat", params={"repo": "demo"}, headers=headers),
              w.http.post("/chat/send", json={"repo": "demo", "message": "x"}, headers=headers)):
        assert r.status_code == 403
    assert not w.agent.calls


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost", "[::1]:8000"])
def test_loopback_names_are_served(make, host):
    assert make().http.get("/chat", params={"repo": "demo"}, headers={"host": host}).status_code == 200


def test_the_default_database_does_not_depend_on_the_start_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    urls = set()
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        monkeypatch.chdir(tmp_path / name)
        urls.add(load_settings({}).database_url)
    assert urls == {f"sqlite:///{tmp_path}/home/openspec/data/openspec-ui/openspec-ui.sqlite3"}
    assert load_settings({"OPENSPEC_UI_DATABASE_URL": "postgresql://db/x"}).database_url == "postgresql://db/x"
    assert load_settings({"OPENSPEC_UI_DATABASE_URL": "sqlite:///./mine.db"}).database_url == "sqlite:///./mine.db"


def test_the_database_folder_is_created_by_the_migration(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("OPENSPEC_UI_DATABASE_URL", raising=False)
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src" / "openspec_ui" / "migrations"))
    command.upgrade(cfg, "head")
    assert (tmp_path / "home" / "openspec" / "data" / "openspec-ui" / "openspec-ui.sqlite3").is_file()


def test_accept_all_allows_what_is_waiting_and_what_follows_but_not_questions(make):
    inp = {"questions": [{"question": "Which?", "options": [{"label": "A"}]}]}
    w = make([("ask", "Bash", {"command": "one"}), ("ask", "Bash", {"command": "two"}), ("ask", "AskUserQuestion", inp)],
             [("ask", "Bash", {"command": "three"})])
    assert w.view()["accept_all"] is False
    w.send()
    w.waiting()
    assert w.post("accept-all", on=True).json() == {"accept_all": True}
    question = w.wait(lambda v: v["pending"] and v["pending"][0]["kind"] == "question")["pending"][0]
    assert [r.allow for r in w.agent.replies] == [True, True]
    w.post("answer", id=question["id"], answers={"Which?": "A"})
    view = w.wait()
    assert [e["data"]["decision"] for e in view["events"] if e["kind"] == "permission_answer"] == ["auto", "auto"]
    w.post("new")
    assert w.view()["accept_all"] is False
    w.send()
    assert w.waiting()["input"] == {"command": "three"}


def test_accept_all_can_be_turned_off_and_does_not_survive_a_restart(make):
    w = make([("ask", "Bash", {"command": "x"})])
    w.post("accept-all", on=True)
    w.post("accept-all", on=False)
    w.send()
    w.waiting()
    w.post("accept-all", on=True)
    w.wait()
    w.stop()
    w.start()
    assert w.view()["accept_all"] is False
    assert w.http.post("/chat/accept-all", json={"repo": "nope", "on": True}).status_code == 422


def test_accept_all_leaves_destructive_calls_to_the_user(make):
    w = make([("ask", "Bash", {"command": "rm -rf build"}), ("ask", "Bash", {"command": "ls"}),
              ("ask", "Bash", {"command": "sqlite3 a.db 'delete from t'"})])
    w.send()
    first = w.waiting()
    assert first["destructive"] == "rm"
    w.post("accept-all", on=True)  # does not sweep up the one that is waiting
    assert w.view()["pending"][0]["id"] == first["id"] and not w.agent.replies
    w.post("answer", id=first["id"], decision="deny")
    second = w.wait(lambda v: v["pending"] and v["pending"][0]["id"] != first["id"])["pending"][0]
    assert second["destructive"] == "delete from"  # `ls` between them ran without asking
    w.post("answer", id=second["id"], decision="once")
    w.wait()
    assert [r.allow for r in w.agent.replies] == [False, True, True]
