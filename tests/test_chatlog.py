"""The Chat Log: repository reads, listing and search, turn grouping and the routes."""
from datetime import datetime, timedelta, timezone

import pytest

import chat_helpers as h
from openspec_ui.chatlog import ChatLog, turns
from openspec_ui.db.models import ChatEvent, ChatSession
from openspec_ui.runner.events import AgentEvent, EventKind

NOW = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)


def seed(repo, name="old", workspace="default", closed=True, at=NOW, lines=(("user", {"text": "hi", "change": "add-x", "phase": "build"}),)):
    s = repo.add_chat(ChatSession(user_id="local", workspace_id=workspace, repo=name, closed=closed, created_at=at, updated_at=at))
    for seq, (kind, payload) in enumerate(lines):
        repo.add_chat_event(ChatEvent(session_id=s.id, user_id="local", workspace_id=workspace, repo=name, seq=seq,
                                      kind=kind, payload=payload, created_at=at + timedelta(seconds=seq)))
    return s


def ev(seq, kind, **payload):
    return ChatEvent(session_id=None, user_id="u", workspace_id="w", repo="r", seq=seq, kind=kind, payload=payload, created_at=NOW)


# --- repository reads

def test_reads_return_only_this_workspace(repo):
    mine, other = seed(repo), seed(repo, workspace="other")
    assert [s.id for s in repo.chat_sessions("default")] == [mine.id]
    assert repo.chat_session("default", other.id) is None and repo.chat_session("default", mine.id).id == mine.id
    assert [e.session_id for e in repo.workspace_chat_events("default")] == [mine.id]


# --- listing and filtering

def test_a_closed_conversation_of_an_unregistered_repo_is_listed(repo):
    seed(repo, "gone", closed=True, at=NOW)
    seed(repo, "demo", closed=False, at=NOW + timedelta(days=1))
    listed = ChatLog(repo, "default").sessions()
    assert [(s["repo"], s["open"]) for s in listed["sessions"]] == [("demo", True), ("gone", False)]  # newest first
    assert listed["repos"] == ["demo", "gone"] and listed["changes"] == ["add-x"] and listed["sessions"][1]["turns"] == 1


def test_nothing_recorded(repo):
    assert ChatLog(repo, "default").sessions() == {"sessions": [], "total": 0, "repos": [], "changes": []}


def test_search_finds_a_command_and_ignores_case(repo):
    seed(repo, lines=(("user", {"text": "go", "change": None, "phase": "explore"}),
                      ("tool_call", {"tool": "Bash", "input": {"command": "pytest -q\nFrobnicate --now"}})))
    seed(repo, "other")
    found = ChatLog(repo, "default").sessions(q="  frobNICATE")["sessions"]
    assert len(found) == 1 and found[0]["matches"] == [{"kind": "tool_call", "line": "Frobnicate --now"}]


def test_search_finds_non_ascii_text(repo):
    seed(repo, lines=(("user", {"text": "héllo wörld, 你好"}), ("message", {"text": "Ça va"})))
    log = ChatLog(repo, "default")
    assert log.sessions(q="WÖRLD")["sessions"] and log.sessions(q="你好")["sessions"] and log.sessions(q="ça")["sessions"]


def test_filters_combine_and_no_match(repo):
    seed(repo, "a", at=NOW, lines=(("user", {"text": "alpha", "change": "c1"}),))
    seed(repo, "a", at=NOW + timedelta(days=5), lines=(("user", {"text": "alpha", "change": "c2"}),))
    seed(repo, "b", at=NOW + timedelta(days=5), lines=(("user", {"text": "alpha", "change": "c2"}),))
    log = ChatLog(repo, "default")
    assert len(log.sessions(repo="a")["sessions"]) == 2 and len(log.sessions(change="c2")["sessions"]) == 2
    assert len(log.sessions(since="2026-03-12")["sessions"]) == 2
    assert len(log.sessions(repo="a", change="c2", since="2026-03-12", q="alpha")["sessions"]) == 1
    none = log.sessions(repo="a", change="c1", since="2026-03-12")
    assert none["sessions"] == [] and none["total"] == 3
    assert log.sessions(q="zzz")["sessions"] == []


# --- turns

def test_turns_finished_and_not(repo):
    done = [ev(0, "user", text="one", change="c", phase="build"),
            ev(1, "message", text="said"),
            ev(2, "tool_call", tool="Bash", input={"command": "ls"}),
            ev(3, "file_edit", tool="Write", path="/a"),
            ev(4, "permission_request", tool="Bash", input={"command": "ls"}),
            ev(5, "permission_answer", tool="Bash", input={"command": "ls"}, decision="once"),
            ev(6, "permission_answer", tool="Bash", input={"command": "rm"}, decision="auto"),
            ev(7, "permission_answer", tool="Bash", input={"command": "ls"}, decision="session"),
            ev(8, "permission_request", tool="Bash", input={"command": "x"}),
            ev(9, "permission_answer", tool="Bash", input={"command": "x"}, decision="deny", why="the turn ended"),
            ev(10, "permission_request", tool="Bash", input={"command": "y"}),
            ev(11, "permission_answer", tool="Bash", input={"command": "y"}, decision="deny"),
            ev(12, "refused", tool="Bash", input={"command": "z"}),
            ev(13, "finished", status="done", duration_ms=1500, usage={"input": 3, "output": 4}),
            ev(14, "user", text="two", change=None, phase="explore"),
            ev(15, "message", text="partial")]
    first, second = turns(done)
    assert first["finished"] and first["status"] == "done" and first["duration_ms"] == 1500 and first["usage"] == {"input": 3, "output": 4}
    assert first["counts"] == {"actions": 2, "denied": 2, "refused": 1, "auto": 2}
    assert [a["by"] for a in first["actions"] if a["kind"] == "permission_answer"] == ["user", "auto", "auto", "system", "user"]
    assert first["messages"] == [{"kind": "message", "text": "said"}]
    assert (second["text"], second["finished"], second["status"], second["duration_ms"], second["usage"]) == ("two", False, None, None, None)


# --- the routes

@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns):
        worlds.append(h.World(tmp_path, turns))
        return worlds[-1]

    yield build
    for w in worlds:
        w.stop()


def rows(w):
    return [(e.session_id, e.seq, e.kind, e.payload) for e in w.repo.workspace_chat_events("default")]


def test_routes_list_and_read_a_conversation_without_changing_it(make):
    w = make([h.say("one"), AgentEvent(EventKind.TOOL_CALL, {"tool": "Bash", "input": {"command": "make"}}), h.usage(input_tokens=3, output_tokens=4)],
             [h.say("two")])
    w.send("first", change="add-x")
    w.wait()
    w.send("second")
    w.wait()
    before = rows(w)
    listed = w.http.get("/log/sessions", params={"q": "make"}).json()
    assert [s["turns"] for s in listed["sessions"]] == [2] and listed["sessions"][0]["changes"] == ["add-x"]
    one = w.http.get(f"/log/sessions/{listed['sessions'][0]['id']}").json()
    first, second = one["turn_list"]
    assert first["text"] == "first" and first["counts"]["actions"] == 1 and first["usage"]["input"] == 3 and second["text"] == "second"
    assert w.http.get("/log/sessions", params={"since": "nope"}).status_code == 422
    assert w.http.get("/log/sessions/" + "0" * 32).status_code == 404 and w.http.get("/log/sessions/not-an-id").status_code == 404
    assert rows(w) == before  # reading changed nothing
