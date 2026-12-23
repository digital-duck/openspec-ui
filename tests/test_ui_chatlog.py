"""The Chat Log page over the real engine API."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel
from streamlit.testing.v1 import AppTest

import roadmap_stub as stub
from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.db.models import ChatEvent, ChatSession
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.ui.client import ApiClient

APP = str(Path(__file__).parents[1] / "src" / "openspec_ui" / "ui" / "app.py")
NOW = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / "stores"
    folder.mkdir()
    stub.make_store(folder)
    settings = replace(settings_for(tmp_path), graph_store_binary=stub.graph_store(folder))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    repo = SqlRepository(db)
    with TestClient(create_app(repo, settings)) as http:
        yield repo, ApiClient("http://engine.test", http=http)


def record(repo, name, lines, at=NOW):
    s = repo.add_chat(ChatSession(user_id="local", workspace_id="default", repo=name, closed=True, created_at=at, updated_at=at))
    for seq, (kind, payload) in enumerate(lines):
        repo.add_chat_event(ChatEvent(session_id=s.id, user_id="local", workspace_id="default", repo=name, seq=seq,
                                      kind=kind, payload=payload, created_at=at + timedelta(seconds=seq)))
    return s


TALK = [("user", {"text": "please <b>fix</b> café", "change": "add-x", "phase": "build"}),
        ("message", {"text": "On it."}),
        ("tool_call", {"tool": "Bash", "input": {"command": "pytest -q --frobnicate"}}),
        ("permission_request", {"tool": "Bash", "input": {"command": "pytest -q --frobnicate"}}),
        ("permission_answer", {"tool": "Bash", "input": {"command": "pytest -q --frobnicate"}, "decision": "deny"}),
        ("finished", {"status": "done", "duration_ms": 2000, "usage": {"input": 11, "output": 7}}),
        ("user", {"text": "and again", "change": "add-x", "phase": "build"}),
        ("message", {"text": "half way"})]


def open_log(client, **params) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.run()
    at.switch_page("chat_log_page.py").run()
    if params:
        at.query_params.update(params)
        at.run()
    assert not at.exception, at.exception
    return at


def text(at) -> str:
    kinds = ("markdown", "caption", "error", "success", "info", "warning", "subheader", "header", "title")
    return " | ".join(str(getattr(e, "value", "")) for kind in kinds for e in getattr(at, kind))


def test_empty_log_says_so(world):
    at = open_log(world[1])
    assert "No conversation has been recorded" in text(at) and "not recorded" in text(at)


def test_the_list_filters_and_the_empty_state(world):
    repo, client = world
    record(repo, "gone", TALK)
    record(repo, "demo", [("user", {"text": "other", "change": "add-y"})], at=NOW + timedelta(days=1))
    at = open_log(client)
    assert "2 conversations" in text(at) and [o for o in at.selectbox(key="log_repo").options] == ["All", "demo", "gone"]
    at.selectbox(key="log_repo").set_value("gone").run()
    assert "1 conversation," in text(at)
    at.text_input(key="log_q").input("FROBNICATE").run()
    assert "1 conversation," in text(at) and "frobnicate" not in text(at)  # the list stays links only
    at.text_input(key="log_q").input("nowhere").run()
    assert "Nothing matches these filters" in text(at)


def test_a_conversation_is_read_turn_by_turn(world):
    repo, client = world
    s = record(repo, "gone", TALK)
    at = open_log(client, session=str(s.id))
    shown = text(at)
    assert "Turn 1" in shown and "Turn 2" in shown and "Done in 2s" in shown and "11 in, 7 out" in shown
    assert "not finished" in shown and "please <b>fix</b> café" in shown and "On it." in shown
    assert [e.label for e in at.expander] == ["1 action, 1 denied, 0 refused, 0 accepted automatically",
                                              "0 actions, 0 denied, 0 refused, 0 accepted automatically"]
    assert [c.value for c in at.code] == ["pytest -q --frobnicate", "pytest -q --frobnicate"]  # the command, and the denied request
    assert "Denied" in shown and "you answered" in shown
    assert not at.chat_message[0].markdown[0].proto.allow_html  # logged text is data, never HTML


def test_an_unknown_conversation_is_an_error_not_a_crash(world):
    repo, client = world
    record(repo, "gone", TALK)
    assert "Cannot open the conversation" in str([e.proto for e in open_log(client, session="0" * 32).error])


def test_the_picked_conversation_stays_open_when_the_address_loses_it(world):
    repo, client = world
    s = record(repo, "gone", TALK)
    at = open_log(client, session=str(s.id))
    del at.query_params["session"]
    at.text_input(key="log_q").input("nowhere").run()
    assert "Turn 1" in text(at) and at.query_params["session"] in (str(s.id), [str(s.id)])


def test_the_console_keeps_its_place_after_a_visit_to_the_log(world):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = world[1]
    at.run()
    at.selectbox(key="roadmap_view").set_value("specs").run()
    before = at.selectbox(key="roadmap_repo").value
    at.switch_page("chat_log_page.py").run()
    at.switch_page("console_page.py").run()
    assert not at.exception, at.exception
    assert at.selectbox(key="roadmap_repo").value == before and at.selectbox(key="roadmap_view").value == "specs"


def test_the_change_options_follow_the_repo(world):
    repo, client = world
    record(repo, "gone", TALK)
    record(repo, "demo", [("user", {"text": "other", "change": "add-y"})])
    at = open_log(client)
    assert at.selectbox(key="log_change").options == ["All", "add-x", "add-y"]
    at.selectbox(key="log_change").set_value("add-y").run()
    at.selectbox(key="log_repo").set_value("gone").run()
    assert at.selectbox(key="log_change").options == ["All", "add-x"]
    assert at.selectbox(key="log_change").value == "All" and "1 conversation," in text(at) and not at.exception
    at.selectbox(key="log_repo").set_value("All").run()
    assert at.selectbox(key="log_change").options == ["All", "add-x", "add-y"]


def test_each_turn_shows_its_own_model_and_an_older_turn_none(world):
    repo, client = world
    s = record(repo, "gone", [
        ("user", {"text": "one", "change": None, "phase": "explore"}),
        ("finished", {"status": "done", "duration_ms": 1000, "usage": None, "model": "claude-opus-9"}),
        ("user", {"text": "two", "change": None, "phase": "explore"}),
        ("finished", {"status": "done", "duration_ms": 1000, "usage": None, "model": "claude-haiku-9"}),
        ("user", {"text": "three", "change": None, "phase": "explore"}),
        ("finished", {"status": "done", "duration_ms": 1000, "usage": None})])
    captions = [c.value for c in open_log(client, session=str(s.id)).caption if c.value.startswith("Turn ")]
    assert "model `claude-opus-9`" in captions[0] and "model `claude-haiku-9`" in captions[1]
    assert "model" not in captions[2]
