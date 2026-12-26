import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.cli import ui_command
from openspec_ui.config import Settings, load_settings
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.ui.client import ApiClient, ApiError


@pytest.fixture
def api(tmp_path):
    settings = settings_for(tmp_path)
    db = make_engine(settings); SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as tc:
        yield ApiClient("http://engine.test", http=tc)


def test_the_log_methods_read_an_empty_log(api):
    assert api.log_sessions() == {"sessions": [], "total": 0, "repos": [], "changes": []}


def test_not_found_and_validation_errors_carry_the_engine_message(api):
    with pytest.raises(ApiError) as e:
        api.log_session("00000000-0000-0000-0000-000000000000")
    assert e.value.status == 404 and "unknown conversation" in e.value.message
    with pytest.raises(ApiError) as e:
        api._call("POST", "/chat/send", json={})
    assert e.value.status == 422 and e.value.message


def test_the_gated_workflow_routes_are_gone(api):
    for path in ("/runs", "/runs/00000000-0000-0000-0000-000000000000"):
        with pytest.raises(ApiError) as e:
            api._call("GET", path)
        assert e.value.status == 404
    with pytest.raises(ApiError) as e:
        api._call("POST", "/runs", json={"change_name": "x"})
    assert e.value.status in (404, 405)


def test_unreachable_engine_message_names_the_address():
    with pytest.raises(ApiError) as e:
        ApiClient("http://127.0.0.1:1").log_sessions()
    assert "unreachable" in e.value.message and "http://127.0.0.1:1" in e.value.message


def test_api_url_setting_defaults_from_bind_address():
    assert Settings().api_url == "http://127.0.0.1:8001"
    assert load_settings({"OPENSPEC_UI_BIND_PORT": "9000"}).api_url == "http://127.0.0.1:9000"
    assert load_settings({"OPENSPEC_UI_API_URL": "http://x:1"}).api_url == "http://x:1"


def test_ui_command_is_loopback_streamlit_run(tmp_path):
    argv, env = ui_command(Settings(api_url="http://127.0.0.1:9000"), 8600)
    assert argv[1:4] == ["-m", "streamlit", "run"] and argv[4].endswith("ui/app.py")
    assert argv[argv.index("--server.address") + 1] == "127.0.0.1"
    assert argv[argv.index("--server.port") + 1] == "8600"
    assert env["OPENSPEC_UI_API_URL"] == "http://127.0.0.1:9000"
