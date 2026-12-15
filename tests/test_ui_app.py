from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel
from streamlit.testing.v1 import AppTest

from helpers import PY, happy_runner, make_target_repo, settings_for
from openspec_ui.api import create_app
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.runner.base import FakeRunner, done_turn, question_turn
from openspec_ui.ui import views
from openspec_ui.ui.client import ApiClient

APP = str(Path(__file__).parents[1] / "src" / "openspec_ui" / "ui" / "app.py")


def make_world(tmp_path, runner=None, test_cmd=None):
    settings = settings_for(tmp_path, make_target_repo(tmp_path), test_cmd)
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = runner or happy_runner()
    eng = Engine(SqlRepository(db), settings, lambda: runner)
    tc = TestClient(create_app(eng)); tc.__enter__()
    return eng, tc, ApiClient("http://engine.test", http=tc)


@pytest.fixture
def world(tmp_path):
    eng, tc, client = make_world(tmp_path)
    yield eng, client, tmp_path
    tc.__exit__(None, None, None)


def app(client) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=15)
    at.session_state["_client"] = client
    return at.run()


def all_text(at):
    out = []
    for kind in ("markdown", "caption", "error", "success", "info", "warning", "subheader", "header"):
        out += [str(getattr(e, "value", "")) for e in getattr(at, kind)]
    return " | ".join(out)


def test_empty_state_shows_start_form(world):
    _, client, _ = world
    at = app(client)
    assert not at.exception
    assert "No runs yet" in all_text(at) and "Start a run" in all_text(at)
    assert at.text_input(key="reviewer")


def test_unreachable_engine_shows_error_not_crash():
    at = app(ApiClient("http://127.0.0.1:1"))
    assert not at.exception
    assert any("unreachable" in e.value.lower() and "127.0.0.1:1" in e.value for e in at.error)


def test_start_run_then_select_it(world):
    _, client, _ = world
    at = app(client)
    at.text_input[1].set_value("demo")  # change name (index 0 is reviewer)
    at.text_area[0].set_value("make it so")
    at.button[0].click().run()
    assert not at.exception
    assert at.selectbox(key="selected_run").value
    assert "demo" in all_text(at) and any("Continue run" in b.label for b in at.button)
    assert any("created" in s.value for s in at.success)
    assert "make it so" in all_text(at)


def test_continue_shows_gate_with_proposal_and_approve(world):
    eng, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    at = app(client)
    assert not at.exception
    assert "Waiting for your decision: proposal" in all_text(at)  # state badge, in words
    assert "Approve the proposal" in all_text(at)
    assert "# Proposal" in " ".join(m.value for m in at.markdown)
    at.form_submit_button[0].click().run()  # Approve
    assert not at.exception
    assert client.run(rid)["state"] == "idle"
    assert [d["type"] for d in client.decisions(rid)] == ["approve"]
    assert any("Decision recorded" in s.value for s in at.success)


def test_request_changes_needs_a_comment(world):
    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    at = app(client)
    at.form_submit_button[1].click().run()  # Request changes, empty comment
    assert any("Add a comment explaining what should change" in e.value for e in at.error)
    assert client.decisions(rid) == [] and client.run(rid)["pending_gate"] == "proposal"
    at.text_area(key=f"comment_{rid}_proposal").set_value("narrow the scope")
    at.form_submit_button[1].click().run()
    assert [d["type"] for d in client.decisions(rid)] == ["request_changes"]
    assert client.decisions(rid)[0]["comment"] == "narrow the scope"


def test_reviewer_name_is_recorded(world):
    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    at = app(client)
    at.text_input(key="reviewer").set_value("wen").run()
    at.form_submit_button[0].click().run()
    assert client.decisions(rid)[0]["user_id"] == "wen"


def test_engine_conflict_is_shown_verbatim_and_gate_stays_open(world):
    from openspec_ui.ui.client import ApiError

    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    real = client.decide
    message = "run is not waiting at gate 'proposal' (state=idle, pending=None)"

    def rejecting(*a, **kw):
        real_calls.append(a)
        raise ApiError(message, 409)

    real_calls = []
    client.decide = rejecting  # the engine says no while the page still shows the gate
    at = app(client)
    at.form_submit_button[0].click().run()
    assert not at.exception and real_calls
    assert any(message in e.value for e in at.error)  # engine's own words
    assert not at.success  # nothing claimed as recorded
    assert at.form_submit_button  # the gate (decision form) is still on the page
    assert client.decisions(rid) == []


def test_stale_page_does_not_double_decide(world):
    """If the gate was already decided elsewhere, the page re-reads state and shows no decision form."""
    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    at = app(client)
    client.decide(rid, "proposal", "approve", None)  # e.g. via the CLI
    at.form_submit_button[0].click().run()
    assert not at.exception
    assert [d["type"] for d in client.decisions(rid)] == ["approve"]  # exactly one


def test_question_card_options_and_answer(tmp_path):
    runner = FakeRunner([question_turn("Which db?", ["sqlite", "postgres"])])
    eng, tc, client = make_world(tmp_path, runner)
    try:
        rid = client.create_run("demo", "x")["id"]
        client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
        at = app(client)
        assert "Which db?" in all_text(at)
        at.radio(key=f"answer_choice_{rid}").set_value("postgres")
        at.form_submit_button[0].click().run()
        assert not at.exception
        assert client.run(rid)["state"] == "idle"
        assert client.decisions(rid)[0]["comment"] == "postgres"
        assert any("Continue the run" in s.value for s in at.success)
    finally:
        tc.__exit__(None, None, None)


def test_question_without_options_uses_free_text(tmp_path):
    runner = FakeRunner([question_turn("Describe it", [])])
    eng, tc, client = make_world(tmp_path, runner)
    try:
        rid = client.create_run("demo", "x")["id"]
        client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
        at = app(client)
        at.form_submit_button[0].click().run()  # empty answer
        assert any("Write an answer first" in e.value for e in at.error)
        assert client.decisions(rid) == []
        at.text_area(key=f"answer_text_{rid}").set_value("free text")
        at.form_submit_button[0].click().run()
        assert client.decisions(rid)[0]["comment"] == "free text"
    finally:
        tc.__exit__(None, None, None)


def run_to_after_tests(client, rid):
    for gate in ("proposal", "design", "tasks", "before_apply"):
        r = client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
        assert r["pending_gate"] == gate, r
        client.decide(rid, gate, "approve", None)
    r = client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    assert r["pending_gate"] == "after_tests"


def test_after_tests_failing_is_stated_in_words(tmp_path):
    fail = f"{PY} -c \"import sys; print('1 failed'); sys.exit(1)\""
    eng, tc, client = make_world(tmp_path, test_cmd=fail)
    try:
        rid = client.create_run("demo", "x")["id"]
        run_to_after_tests(client, rid)
        at = app(client)
        assert not at.exception
        assert "Approve the result after tests" in all_text(at)
        assert any("Tests failed (exit code 1)" in e.value for e in at.error)
        assert any("1 failed" in c.value for c in at.code)  # output shown
        assert any("+x = 1" in c.value for c in at.code)  # diff shown
    finally:
        tc.__exit__(None, None, None)


def test_last_approval_offers_finish_run(world):
    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    run_to_after_tests(client, rid)
    client.decide(rid, "after_tests", "approve", None)
    at = app(client)
    assert any(b.label == "Finish run" for b in at.button)
    at.button(key=f"continue_{rid}").click().run()
    assert not at.exception
    import time
    for _ in range(40):
        if client.run(rid)["state"] == "done":
            break
        time.sleep(0.1)
    assert client.run(rid)["state"] == "done"


def test_after_tests_passing(world):
    eng, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    run_to_after_tests(client, rid)
    at = app(client)
    assert any("Tests passed (exit code 0)" in s.value for s in at.success)


def test_trace_scope_and_history_tabs(world):
    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    client._call("POST", f"/runs/{rid}/advance", params={"wait": "true"})
    client.decide(rid, "proposal", "approve", "fine", "wen")
    at = app(client)
    assert any("internal reasoning is not captured" in c.value for c in at.caption)
    at.get("segmented_control")[0].set_value("Decisions").run()
    assert not at.exception
    df = at.dataframe[0].value
    assert list(df["Decision"]) == ["approve"] and list(df["By"]) == ["wen"]


def test_idle_run_shows_continue_and_it_calls_engine(world):
    _, client, _ = world
    rid = client.create_run("demo", "x")["id"]
    at = app(client)
    at.button(key=f"continue_{rid}").click().run()
    assert not at.exception
    # background advance was requested; state is running or already at the gate
    assert client.run(rid)["state"] in ("running", "waiting_gate")


def test_timer_only_while_running():
    assert views.refresh_interval("running") == views.REFRESH_SECONDS
    for state in ("idle", "waiting_gate", "waiting_answer", "failed", "cancelled", "done"):
        assert views.refresh_interval(state) is None


def test_summarize_event_covers_kinds():
    ev = lambda kind, **d: {"kind": kind, "data": d}
    assert views.summarize_event(ev("message", text="hi")) == "hi"
    assert views.summarize_event(ev("file_edit", tool="Write", path="a.py")) == "Write a.py"
    assert views.summarize_event(ev("tool_call", tool="Bash", input={"command": "ls"})) == "Bash ls"
    assert "exited with code 1" in views.summarize_event(ev("test_output", command="pytest", exit_code=1))
    assert views.summarize_event(ev("commit", sha="abcdef123456", message="m")).startswith("abcdef12")
    assert views.summarize_event(ev("error", reason="boom")) == "boom"
