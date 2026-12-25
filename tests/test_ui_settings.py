"""The Settings page over the real engine API."""
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlmodel import SQLModel
from streamlit.testing.v1 import AppTest

from helpers import settings_for
from openspec_ui.api import create_app
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.ui.client import ApiClient

APP = str(Path(__file__).parents[1] / "src" / "openspec_ui" / "ui" / "app.py")


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    settings = settings_for(tmp_path)
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as http:
        yield settings, ApiClient("http://engine.test", http=http)


def open_settings(client) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["_client"] = client
    at.run()
    at.switch_page("settings_page.py").run()
    assert not at.exception, at.exception
    return at


def text(at) -> str:
    kinds = ("markdown", "caption", "error", "success", "info", "warning", "subheader", "title")
    return " | ".join(str(getattr(e, "value", "")) for kind in kinds for e in getattr(at, kind))


def table(at, index):
    return at.dataframe[index].value.to_dict("records")


def test_the_page_shows_what_is_in_force_the_sign_in_and_the_agents(world):
    at = open_settings(world[1])
    assert [t.value for t in at.title] == ["Settings"]
    assert table(at, 0) == [{"Setting": "Runner", "In force": "claude -p", "From": "the default"},
                            {"Setting": "Model", "In force": "not set, Claude Code decides", "From": "the default"},
                            {"Setting": "Effort", "In force": "not set, Claude Code decides", "From": "the default"},
                            {"Setting": "Turns at once", "In force": "3", "From": "the default"}]
    assert "Claude Code is signed in." in text(at) or "signed in" in text(at).lower() or at.warning
    agents = {a["Agent"]: a for a in table(at, 1)}
    assert set(agents) == {"Claude Code", "Codex CLI", "Gemini CLI"}
    assert agents["Codex CLI"]["Supported"] == "not supported yet" and agents["Claude Code"]["Supported"] == "yes"


def test_an_unsupported_agent_cannot_be_picked(world):
    at = open_settings(world[1])
    assert at.selectbox(key="settings_agent").options == ["Claude Code"]


def test_choices_are_saved_and_shown_with_their_source(world):
    settings, client = world
    at = open_settings(client)
    assert at.selectbox(key="settings_model").options[:2] == ["Default", "opus"]
    at.selectbox(key="settings_model").set_value("sonnet")
    at.selectbox(key="settings_effort").set_value("high")
    at.selectbox(key="settings_max_turns").set_value(5)
    at.button[0].click().run()
    assert "Saved" in text(at)
    assert yaml.safe_load(settings.settings_file.read_text()) == {"model": "sonnet", "effort": "high", "max_turns": 5}
    rows = {r["Setting"]: r for r in table(at, 0)}
    assert rows["Model"]["In force"] == "sonnet" and rows["Model"]["From"] == "your choice on this page"
    assert rows["Turns at once"]["In force"] == "5"
    at.selectbox(key="settings_model").set_value("Default")
    at.button[0].click().run()
    assert "model" not in yaml.safe_load(settings.settings_file.read_text())
    assert {r["Setting"]: r for r in table(at, 0)}["Model"]["From"] == "the default"


def test_the_environment_is_shown_as_the_source(world, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "old-model")
    rows = {r["Setting"]: r for r in table(open_settings(world[1]), 0)}
    assert (rows["Model"]["In force"], rows["Model"]["From"]) == ("old-model", "the engine's environment")


def test_the_agent_sdk_missing_is_said_and_not_saved(world, monkeypatch):
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)
    settings, client = world
    at = open_settings(client)
    assert at.selectbox(key="settings_runner").options == ["Default", "claude -p", "Claude Agent SDK (not installed)"]
    at.selectbox(key="settings_runner").set_value("sdk")
    at.button[0].click().run()
    assert "pip install" in text(at) and not settings.settings_file.exists()


def test_an_unusable_file_is_shown_and_left_alone(world):
    settings, client = world
    settings.settings_file.write_text("model: [")
    at = open_settings(client)
    assert "not valid YAML" in text(at) and "left as it is" in text(at) and not at.button
    assert settings.settings_file.read_text() == "model: ["


def test_an_unreachable_engine_is_said(world):
    class Down(ApiClient):
        def settings(self):
            from openspec_ui.ui.client import ApiError
            raise ApiError("Engine unreachable")

    at = open_settings(Down("http://engine.test", http=world[1]._http))
    assert "Engine unreachable" in text(at) or at.error


def test_the_page_shows_the_repo_store_command_and_checkout_read_only(tmp_path, monkeypatch):
    import roadmap_stub as stub
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    folder = tmp_path / "co"
    folder.mkdir()
    base = tmp_path / "stores"
    base.mkdir()
    settings = replace(settings_for(tmp_path), store_command=stub.graph_store(base), store_dirs=(folder,))
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    with TestClient(create_app(SqlRepository(db), settings)) as http:
        at = open_settings(ApiClient("http://engine.test", http=http))
    rows = [r for i in range(len(at.dataframe)) for r in table(at, i) if "Command" in r]
    assert rows == [{"Command": stub.graph_store(base), "Version": "graph-store-stub 9.9", "Checkout": str(folder)}]
    assert "OPENSPEC_UI_STORE_COMMAND" in text(at) and "OPENSPEC_UI_STORE_DIR" in text(at)


def test_the_repo_store_block_says_when_no_checkout_is_set(world):
    at = open_settings(world[1])
    rows = [r for i in range(len(at.dataframe)) for r in table(at, i) if "Command" in r]
    assert len(rows) == 1 and rows[0]["Checkout"] == "the command's own"
