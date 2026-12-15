import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from helpers import happy_runner, make_target_repo, settings_for
from openspec_ui.api import create_app
from openspec_ui.cli import ui_command
from openspec_ui.config import Settings, load_settings
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.ui.client import ApiClient, ApiError


@pytest.fixture
def api(tmp_path):
    settings = settings_for(tmp_path, make_target_repo(tmp_path))
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    runner = happy_runner()
    with TestClient(create_app(Engine(SqlRepository(db), settings, lambda: runner))) as tc:
        yield ApiClient("http://engine.test", http=tc)


def test_round_trip_through_every_method(api):
    run = api.create_run("demo", "x")
    assert api.runs()[0]["id"] == run["id"] and api.run(run["id"])["state"] == "idle"
    api._call("POST", f"/runs/{run['id']}/advance", params={"wait": "true"})
    assert api.run(run["id"])["pending_gate"] == "proposal"
    assert any(a["id"] == "proposal" and a["exists"] for a in api.artifacts(run["id"]))
    assert api.diff(run["id"])["files"] and api.evidence(run["id"]) == [] and api.trace(run["id"])["events"]
    d = api.decide(run["id"], "proposal", "approve", "ok", "wen")
    assert d["user_id"] == "wen" and [x["type"] for x in api.decisions(run["id"])] == ["approve"]


def test_conflict_becomes_api_error_with_engine_message(api):
    run = api.create_run("demo", "x")
    with pytest.raises(ApiError) as e:
        api.decide(run["id"], "proposal", "approve", None)
    assert e.value.status == 409 and "not waiting" in e.value.message


def test_not_found_and_validation_errors(api):
    with pytest.raises(ApiError) as e:
        api.run("00000000-0000-0000-0000-000000000000")
    assert e.value.status == 404
    with pytest.raises(ApiError) as e:
        api._call("POST", "/runs", json={})
    assert e.value.status == 422 and e.value.message


def test_unreachable_engine_message_names_the_address():
    with pytest.raises(ApiError) as e:
        ApiClient("http://127.0.0.1:1").runs()
    assert "unreachable" in e.value.message and "http://127.0.0.1:1" in e.value.message


def test_api_url_setting_defaults_from_bind_address():
    assert Settings().api_url == "http://127.0.0.1:8000"
    assert load_settings({"OPENSPEC_UI_BIND_PORT": "9000"}).api_url == "http://127.0.0.1:9000"
    assert load_settings({"OPENSPEC_UI_API_URL": "http://x:1"}).api_url == "http://x:1"


def test_ui_command_is_loopback_streamlit_run(tmp_path):
    argv, env = ui_command(Settings(api_url="http://127.0.0.1:9000"), 8600)
    assert argv[1:4] == ["-m", "streamlit", "run"] and argv[4].endswith("ui/app.py")
    assert argv[argv.index("--server.address") + 1] == "127.0.0.1"
    assert argv[argv.index("--server.port") + 1] == "8600"
    assert env["OPENSPEC_UI_API_URL"] == "http://127.0.0.1:9000"
