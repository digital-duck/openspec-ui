"""The Settings engine: the file, precedence, validation, the routes, and a choice applying to the next turn."""
import sys
import types
from dataclasses import replace

import pytest
import yaml

import chat_helpers as h
from helpers import settings_for
from openspec_ui.app_settings import AppSettings, SettingsError
from openspec_ui.chat import ChatService
from openspec_ui.config import load_settings


@pytest.fixture
def cfg(tmp_path):
    def make(env=None, **kw):
        return AppSettings(replace(settings_for(tmp_path), **kw), env or {})

    return make


def write(cfg, text):
    cfg.path.write_text(text)


# --- 1.1 the module

def test_no_file_means_defaults(cfg):
    c = cfg()
    assert c.values() == {"runner": {"value": "cli", "source": "default"}, "model": {"value": None, "source": "default"},
                          "effort": {"value": None, "source": "default"}, "max_turns": {"value": 3, "source": "default"}}
    assert c.current().model is None and c.current().max_turns == 3 and not c.path.exists()


def test_a_choice_is_kept_in_the_file_and_read_back(cfg):
    c = cfg()
    c.update({"model": "opus", "effort": "high", "max_turns": 5})
    assert yaml.safe_load(c.path.read_text()) == {"model": "opus", "effort": "high", "max_turns": 5}
    assert c.values()["model"] == {"value": "opus", "source": "app"} and c.current().max_turns == 5
    c.update({"model": None})  # back to the default
    assert "model" not in yaml.safe_load(c.path.read_text()) and c.values()["model"]["source"] == "default"
    assert not [p for p in c.path.parent.iterdir() if p.name.startswith(".settings-")]  # no temporary file left


@pytest.mark.parametrize("text", ["model: [", "- a\n- b\n", "model: gpt-9\n", "effort: extreme\n", "max_turns: 11\n", "max_turns: true\n",
                                  "runner: sdk\n", "models: oops\n", "models: ['--evil x']\n"])
def test_an_unreadable_file_is_reported_and_never_overwritten(cfg, text, monkeypatch):
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)
    c = cfg()
    write(c, text)
    with pytest.raises(SettingsError):
        c.values()
    with pytest.raises(SettingsError):
        c.current()
    with pytest.raises(SettingsError):
        c.update({"effort": "low"})
    assert c.path.read_text() == text


def test_a_file_that_cannot_be_read_at_all(cfg):
    c = cfg()
    c.path.mkdir()  # a folder where the file should be
    with pytest.raises(SettingsError, match="cannot be read"):
        c.current()


@pytest.mark.parametrize("key, value", [("runner", "other"), ("model", "gpt-9"), ("model", "--x"), ("effort", "extreme"),
                                        ("max_turns", 0), ("max_turns", 11), ("max_turns", "3"), ("max_turns", True),
                                        ("api_key", "x"), ("binary", "/bin/sh")])
def test_a_value_that_is_not_offered_is_refused_and_nothing_changes(cfg, key, value):
    c = cfg()
    c.update({"model": "sonnet"})
    before = c.path.read_text()
    with pytest.raises(SettingsError):
        c.update({"effort": "low", key: value})  # all or nothing
    assert c.path.read_text() == before


def test_models_beyond_the_names_come_only_from_the_file(cfg):
    c = cfg()
    assert c.choices()["model"] == ["opus", "sonnet", "haiku", "fable"]
    with pytest.raises(SettingsError):
        c.update({"model": "claude-x-1"})
    write(c, "models: [claude-x-1, opus]\n")
    assert c.choices()["model"] == ["opus", "sonnet", "haiku", "fable", "claude-x-1"]
    c.update({"model": "claude-x-1"})
    assert c.current().model == "claude-x-1" and yaml.safe_load(c.path.read_text())["models"] == ["claude-x-1", "opus"]


def test_the_environment_comes_after_the_choice_and_before_the_default(cfg):
    c = cfg(env={"ANTHROPIC_MODEL": "old-model", "OPENSPEC_UI_RUNNER": "cli", "OPENSPEC_UI_MAX_TURNS": "4"}, max_turns=4)
    assert c.values()["model"] == {"value": "old-model", "source": "environment"}
    assert c.values()["max_turns"] == {"value": 4, "source": "environment"} and c.values()["runner"]["source"] == "environment"
    assert c.current().model is None  # nothing chosen: no option is passed, the agent reads its own environment
    c.update({"model": "haiku", "max_turns": 2})
    assert c.values()["model"] == {"value": "haiku", "source": "app"} and c.current().max_turns == 2
    c.update({"model": None, "max_turns": None})
    assert c.values()["model"]["source"] == "environment" and c.current().max_turns == 4


def test_the_settings_file_location(tmp_path):
    assert load_settings({}).settings_file.name == "openspec-ui.settings.yaml"
    assert load_settings({"OPENSPEC_UI_SETTINGS_FILE": str(tmp_path / "s.yaml")}).settings_file == tmp_path / "s.yaml"


# --- 1.4 the routes

@pytest.fixture
def make(tmp_path):
    worlds = []

    def build(*turns, **kw):
        worlds.append(h.World(tmp_path, turns, **kw))
        return worlds[-1]

    yield build
    for w in worlds:
        w.stop()


def test_get_settings_shows_values_sources_choices_agents_and_sign_in(make, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "old-model")
    w = make()
    got = w.http.get("/settings").json()
    assert got["values"]["model"] == {"value": "old-model", "source": "environment"} and got["error"] is None
    assert got["choices"]["effort"] == ["low", "medium", "high", "xhigh", "max"] and got["choices"]["max_turns"] == {"min": 1, "max": 10}
    assert got["file"] == str(w.settings.settings_file) and got["sign_in"] == {"ok": True, "problem": None}
    assert [a["id"] for a in got["agents"]] == ["claude", "codex", "gemini"]
    assert [a["supported"] for a in got["agents"]] == [True, False, False]


def test_put_settings_saves_and_returns_the_new_state(make):
    w = make()
    got = w.http.put("/settings", json={"model": "sonnet", "max_turns": 6}).json()
    assert got["values"]["model"] == {"value": "sonnet", "source": "app"} and got["values"]["max_turns"]["value"] == 6
    assert w.http.put("/settings", json={"effort": "low"}).json()["values"]["model"]["value"] == "sonnet"  # others stay
    assert w.http.put("/settings", json={"model": None}).json()["values"]["model"]["source"] != "app"


@pytest.mark.parametrize("body", [{"model": "gpt-9"}, {"max_turns": 0}, {"max_turns": 11}, {"effort": "x"}, {"runner": "z"},
                                  {"max_turns": "many"}])
def test_a_refused_value_changes_nothing(make, body):
    w = make()
    w.http.put("/settings", json={"model": "haiku"})
    r = w.http.put("/settings", json=body)
    assert r.status_code == 422 and r.json()["detail"]
    assert w.http.get("/settings").json()["values"]["model"]["value"] == "haiku"


def test_program_paths_addresses_and_keys_are_not_settings(make):
    w = make()
    for body in ({"binary": "/bin/sh"}, {"api_url": "http://x"}, {"api_key": "k"}):
        assert w.http.put("/settings", json=body).status_code == 200
    assert not w.settings.settings_file.exists() or yaml.safe_load(w.settings.settings_file.read_text()) in (None, {})


def test_the_agent_sdk_missing_is_said_and_the_choice_not_saved(make, monkeypatch):
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)
    w = make()
    sdk = next(r for r in w.http.get("/settings").json()["choices"]["runner"] if r["id"] == "sdk")
    assert not sdk["available"] and "pip install" in sdk["note"]
    r = w.http.put("/settings", json={"runner": "sdk"})
    assert r.status_code == 422 and "pip install" in r.json()["detail"]
    assert not w.settings.settings_file.exists()


def test_an_unreadable_file_is_shown_not_overwritten_and_no_turn_starts(make):
    w = make([h.say("hi")])
    w.settings.settings_file.write_text("model: [")
    got = w.http.get("/settings").json()
    assert "not valid YAML" in got["error"] and got["values"] is None
    assert w.http.put("/settings", json={"effort": "low"}).status_code == 422
    r = w.send()
    assert r.status_code == 422 and "not valid YAML" in r.json()["detail"] and not w.agent.calls
    assert w.settings.settings_file.read_text() == "model: ["
    w.settings.settings_file.write_text("model: opus\n")  # fixed
    assert w.send().status_code == 202


# --- 1.2, 1.3, 1.5 a choice applies from the next turn

def test_a_model_chosen_applies_from_the_next_turn(make):
    w = make([h.say("a")], [h.say("b")])
    w.send()
    w.wait()
    assert (w.agent.calls[0].model, w.agent.calls[0].effort) == (None, None)
    w.http.put("/settings", json={"model": "opus", "effort": "max"})
    w.send()
    w.wait()
    assert (w.agent.calls[1].model, w.agent.calls[1].effort) == ("opus", "max")


def test_a_running_turn_keeps_what_it_started_with(make):
    w = make([("ask", "Bash", {"command": "x"})])
    w.http.put("/settings", json={"model": "haiku"})
    w.send()
    pending = w.waiting()
    w.http.put("/settings", json={"model": "opus"})
    assert w.agent.calls[0].model == "haiku"
    w.post("answer", id=pending["id"], decision="once")
    w.wait()


def test_the_reported_model_is_in_the_log_turns_with_or_without_one(make):
    w = make([h.say("a"), h.AgentEvent(h.EventKind.FINISHED, {"model": "claude-opus-9"})], [h.say("b")])
    w.send()
    w.wait()
    w.send()
    w.wait()
    session = w.repo.open_chat("default", "demo").id
    listed = w.http.get(f"/log/sessions/{session}").json()["turn_list"]
    assert [t["model"] for t in listed] == ["claude-opus-9", None]
    finished = [e for e in w.view()["events"] if e["kind"] == "finished"]
    assert finished[0]["data"]["model"] == "claude-opus-9" and "model" not in finished[1]["data"]


def test_an_older_turn_without_a_model_shows_none(make):
    from test_chatlog import ev
    from openspec_ui.chatlog import turns

    assert turns([ev(0, "user", text="hi"), ev(1, "finished", status="done")])[0]["model"] is None


def test_the_turn_limit_is_a_setting_read_for_each_turn(tmp_path):
    """Two repos on one engine: raise the limit, lower it below what runs, and a refused value."""
    import asyncio

    from test_limits import BLOCK, folders, service

    async def go():
        chat, _ = service(tmp_path, folders(tmp_path, "a", "b", "c"), limit=1)
        await chat.send("a", "hi")
        from openspec_ui.chat import ChatBusy

        with pytest.raises(ChatBusy):
            await chat.send("b", "hi")
        chat.app_settings.update({"max_turns": 3})  # raised: the next message starts
        await chat.send("b", "hi")
        await chat.send("c", "hi")
        chat.app_settings.update({"max_turns": 1})  # lowered below the three running: they go on
        assert all(chat._repos[r].running for r in "abc")
        for r in "abc":
            with pytest.raises(ChatBusy):
                await chat.send("a" if r == "a" else r, "again")
        await chat.stop("a")
        await chat._repos["a"].task
        with pytest.raises(ChatBusy):  # b and c still run: no further turn until fewer than the limit
            await chat.send("a", "hi")
        for r in "bc":
            await chat.stop(r)
            await chat._repos[r].task
        await chat.send("a", "hi")
        with pytest.raises(SettingsError):
            chat.app_settings.update({"max_turns": 11})
        with pytest.raises(SettingsError):
            chat.app_settings.update({"max_turns": 0})
        assert chat.app_settings.current().max_turns == 1
        await chat.shutdown()

    asyncio.run(go())
