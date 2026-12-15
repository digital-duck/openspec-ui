import time

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from helpers import happy_runner, make_target_repo, settings_for
from openspec_ui.api import create_app
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.runner.base import FakeRunner, question_turn


@pytest.fixture
def client(tmp_path):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    runner = happy_runner()
    eng = Engine(SqlRepository(db), settings, lambda: runner)
    # `with` keeps one event loop alive, so background advance tasks survive between requests.
    with TestClient(create_app(eng)) as c:
        c.runner = runner
        yield c


def new_run(c):
    r = c.post("/runs", json={"change_name": "demo", "intent": "x"})
    assert r.status_code == 201
    return r.json()["id"]


def test_create_list_get(client):
    rid = new_run(client)
    assert client.get(f"/runs/{rid}").json()["state"] == "idle"
    assert [r["id"] for r in client.get("/runs").json()] == [rid]
    assert client.get("/runs/not-a-uuid").status_code == 404


def test_advance_gate_decide_cycle(client):
    rid = new_run(client)
    r = client.post(f"/runs/{rid}/advance?wait=true")
    assert r.json()["pending_gate"] == "proposal"
    assert client.get(f"/runs/{rid}/gate").json()["pending_gate"] == "proposal"
    # gate rules surface as 409
    assert client.post(f"/runs/{rid}/advance?wait=true").status_code == 409
    assert client.post(f"/runs/{rid}/decisions", json={"gate": "design", "type": "approve"}).status_code == 409
    assert client.post(f"/runs/{rid}/decisions", json={"gate": "proposal", "type": "request_changes"}).status_code == 409
    d = client.post(f"/runs/{rid}/decisions", json={"gate": "proposal", "type": "approve", "user_id": "wen"})
    assert d.status_code == 201 and d.json()["user_id"] == "wen" and d.json()["commit_sha"]
    assert [x["type"] for x in client.get(f"/runs/{rid}/decisions").json()] == ["approve"]


def test_events_polling_and_labelling(client):
    rid = new_run(client)
    client.post(f"/runs/{rid}/advance?wait=true")
    t = client.get(f"/runs/{rid}/events").json()
    assert "not captured" in t["scope"] and t["events"]
    last = t["events"][-1]["seq"]
    assert client.get(f"/runs/{rid}/events?after={last}").json()["events"] == []


def test_background_advance_and_sse(client):
    rid = new_run(client)
    r = client.post(f"/runs/{rid}/advance")
    assert r.status_code == 202
    with client.stream("GET", f"/runs/{rid}/events/stream") as s:
        body = "".join(s.iter_text())
    assert "event: trace" in body and "event: state" in body
    for _ in range(50):
        if client.get(f"/runs/{rid}").json()["state"] != "running":
            break
        time.sleep(0.05)
    assert client.get(f"/runs/{rid}").json()["pending_gate"] == "proposal"


def test_answer_endpoint(tmp_path):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = FakeRunner([question_turn("which?", ["a", "b"])])
    c = TestClient(create_app(Engine(SqlRepository(db), settings, lambda: runner)))
    rid = new_run(c)
    r = c.post(f"/runs/{rid}/advance?wait=true").json()
    assert r["state"] == "waiting_answer" and r["pending_question"]["options"] == ["a", "b"]
    assert c.post(f"/runs/{rid}/answer", json={"answer": ""}).status_code == 409
    assert c.post(f"/runs/{rid}/answer", json={"answer": "a"}).status_code == 201


def test_reindex_and_cancel_errors(client):
    rid = new_run(client)
    client.post(f"/runs/{rid}/advance?wait=true")
    client.post(f"/runs/{rid}/decisions", json={"gate": "proposal", "type": "approve"})
    assert client.post(f"/runs/{rid}/reindex").json()["discrepancies"] == []
    assert client.post(f"/runs/{rid}/cancel").status_code == 409  # nothing running


def test_loopback_default():
    from openspec_ui.config import Settings
    assert Settings().bind_host == "127.0.0.1"
