"""The two runners against stand-ins for Claude Code: the same script must give the same behaviour."""
import asyncio
import json
import os
import sys

import pytest

import agent_fakes as fakes
from openspec_ui.agent.base import Reply, RunnerUnavailable, TurnRequest
from openspec_ui.agent.cli_runner import CliRunner
from openspec_ui.agent.sdk_runner import SdkRunner
from openspec_ui.chat import make_runner
from openspec_ui.config import Settings, load_settings
from openspec_ui.runner.events import EventKind


@pytest.fixture(params=["cli", "sdk"])
def world(request, tmp_path, monkeypatch):
    code, store = tmp_path / "code", tmp_path / "store"
    code.mkdir()
    store.mkdir()
    sdk = fakes.sdk_module(tmp_path)
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", sdk)
    binary = fakes.claude_command(tmp_path)

    class World:
        kind, base = request.param, tmp_path

        def runner(self):
            return CliRunner(binary) if self.kind == "cli" else SdkRunner(binary)

        def turn_request(self, prompt="hello", session=None):
            return TurnRequest(cwd=code, prompt=prompt, session_id=session, add_dirs=(store,))

        def ran(self):
            f = tmp_path / "ran"
            return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

        def call(self):
            """(prompt, session resumed, added folders) the agent was started with."""
            if self.kind == "cli":
                call = json.loads((tmp_path / "call.json").read_text())
                argv = call["argv"]
                resumed = argv[argv.index("--resume") + 1] if "--resume" in argv else None
                return call["prompt"], resumed, [a.removeprefix("--add-dir=") for a in argv if a.startswith("--add-dir=")]
            call = sdk.calls[-1]
            return call["prompt"], call["options"].resume, call["options"].add_dirs

    return World()


def turn(world, steps, replies=(), request=None, runner=None):
    """Run one turn; returns (events, what was asked)."""
    fakes.write_script(world.base, steps)
    runner = runner or world.runner()
    asked, replies = [], list(replies)

    async def ask(tool, inp):
        asked.append((tool, inp))
        return replies.pop(0)

    async def go():
        return [e async for e in runner.run_turn(request or world.turn_request(), ask)]

    return asyncio.run(asyncio.wait_for(go(), 30)), asked


def texts(events):
    return [e.data["text"] for e in events if e.kind is EventKind.MESSAGE]


def test_events_come_in_order_and_the_turn_finishes(world):
    events, asked = turn(world, [{"say": "one"}, {"tool": "Read", "input": {"file_path": "a"}, "allowed": True},
                                 {"tool": "Write", "input": {"file_path": "b"}, "allowed": True}, {"say": "two"}])
    assert [e.kind for e in events] == [EventKind.MESSAGE, EventKind.TOOL_CALL, EventKind.FILE_EDIT, EventKind.MESSAGE,
                                        EventKind.FINISHED]
    assert texts(events) == ["one", "two"] and not asked
    assert events[-1].data == {"status": "done", "session_id": "s-1", "duration_ms": 42,
                               "usage": {"input": 11, "output": 7, "cache_read": 100, "cache_write": 5}}


def test_no_usage_is_left_empty(world):
    events, _ = turn(world, [{"no_usage": True}])
    assert events[-1].data["usage"] is None


def test_prompt_resume_and_the_store_folder(world):
    events, _ = turn(world, [{"say": "again"}], request=world.turn_request("--help me", session="s-9"))
    prompt, resumed, added = world.call()
    assert prompt == "--help me" and resumed == "s-9" and added == [str(world.base / "store")]
    assert events[-1].data["session_id"] == "s-9"


def test_a_tool_runs_only_when_allowed(world):
    steps = [{"tool": "Bash", "input": {"command": "yes-1"}}, {"tool": "Bash", "input": {"command": "no-2"}}]
    events, asked = turn(world, steps, replies=[Reply(True), Reply(False, message="nope")])
    assert [inp["command"] for _, inp in asked] == ["yes-1", "no-2"]
    assert world.ran() == [["Bash", {"command": "yes-1"}]]
    assert [e.data["input"] for e in events if e.kind is EventKind.REFUSED] == [{"command": "no-2"}]


def test_a_question_gets_the_answer(world):
    inp = {"questions": [{"question": "Which?", "options": [{"label": "A"}]}]}
    turn(world, [{"tool": "AskUserQuestion", "input": inp}], replies=[Reply(True, updated_input={**inp, "answers": {"Which?": "A"}})])
    assert world.ran()[0][1]["answers"] == {"Which?": "A"}


def test_nothing_runs_if_asking_fails(world):
    """A failure to get an answer is a denial."""
    events, _ = turn(world, [{"tool": "Bash", "input": {"command": "x"}}], replies=[])  # ask raises IndexError
    assert world.ran() == []


def test_api_keys_are_not_passed_on(world, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-secret")
    monkeypatch.setenv("ANTHROPIC_MODEL", "kept")
    events, _ = turn(world, [{"env": "ANTHROPIC_API_KEY"}, {"env": "ANTHROPIC_AUTH_TOKEN"}, {"env": "ANTHROPIC_MODEL"}])
    assert texts(events) == ["ANTHROPIC_API_KEY=", "ANTHROPIC_AUTH_TOKEN=", "ANTHROPIC_MODEL=kept"]


def test_stop_ends_the_turn_and_keeps_what_came(world):
    fakes.write_script(world.base, [{"say": "working"}, {"hang": True}, {"say": "never"}])
    runner = world.runner()

    async def go():
        events = []
        async for e in runner.run_turn(world.turn_request(), None):
            events.append(e)
            if e.kind is EventKind.MESSAGE:
                await asyncio.sleep(0.1)
                asyncio.create_task(runner.cancel())
        return events

    events = asyncio.run(asyncio.wait_for(go(), 30))
    assert texts(events) == ["working"] and events[-1].data["status"] == "stopped"
    assert [e.kind for e in events].count(EventKind.FINISHED) == 1


def test_stop_before_the_start(world):
    fakes.write_script(world.base, [{"hang": True}])
    runner = world.runner()

    async def go():
        await runner.cancel()
        return [e async for e in runner.run_turn(world.turn_request(), None)]

    events = asyncio.run(asyncio.wait_for(go(), 30))
    assert events[-1].data["status"] == "stopped"


def test_cli_command_never_bypasses_permissions(tmp_path):
    cmd = CliRunner().command(TurnRequest(cwd=tmp_path, prompt="p"), "/tmp/x.sock")
    assert "--permission-prompt-tool" in cmd and "p" not in cmd
    assert not any(a in cmd for a in ("--dangerously-skip-permissions", "--permission-mode", "--allowedTools"))


def test_cli_failures_are_reported(tmp_path):
    async def go(binary):
        return [e async for e in CliRunner(binary).run_turn(TurnRequest(cwd=tmp_path, prompt="p"), None)]

    events = asyncio.run(go(str(tmp_path / "absent")))
    assert "cannot start" in events[0].data["reason"] and events[-1].data["status"] == "error"
    broken = tmp_path / "broken"
    broken.write_text("#!/bin/sh\necho oops\necho 'bad login' >&2\nexit 3\n")
    broken.chmod(0o755)
    events = asyncio.run(go(str(broken)))
    assert [e.data.get("reason") for e in events[:2]] == ["unparseable output", "bad login"]
    assert events[-1].data["status"] == "error"


def test_the_runner_setting(tmp_path, monkeypatch):
    assert load_settings({}).runner == "cli" and load_settings({"OPENSPEC_UI_RUNNER": " SDK "}).runner == "sdk"
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", None)  # importing it fails, as when not installed
    assert make_runner(Settings()).name == "cli"
    with pytest.raises(RunnerUnavailable, match=r"pip install 'openspec-console\[sdk\]'.*OPENSPEC_UI_RUNNER=cli"):
        make_runner(Settings(runner="sdk"))
    with pytest.raises(RunnerUnavailable, match="'cli' or 'sdk'"):
        make_runner(Settings(runner="other"))


# --- model and effort (the Settings page)

def chosen(world):
    """(model, effort) the agent was started with; None where no option was passed."""
    if world.kind == "cli":
        argv = json.loads((world.base / "call.json").read_text())["argv"]
        return tuple(argv[argv.index(f"--{name}") + 1] if f"--{name}" in argv else None for name in ("model", "effort"))
    options = sdk_calls(world)[-1]["options"]
    return getattr(options, "model", None), getattr(options, "effort", None)


def sdk_calls(world):
    return sys.modules["claude_agent_sdk"].calls


def test_model_and_effort_are_passed_only_when_set(world):
    turn(world, [{"say": "x"}])
    assert chosen(world) == (None, None)
    request = world.turn_request()
    from dataclasses import replace
    turn(world, [{"say": "x"}], request=replace(request, model="opus"))
    assert chosen(world) == ("opus", None)
    turn(world, [{"say": "x"}], request=replace(request, model="claude-x-1", effort="high"))
    assert chosen(world) == ("claude-x-1", "high")


def test_the_model_the_agent_reported_is_on_the_finished_event(world):
    events, _ = turn(world, [{"model": "claude-opus-9"}, {"say": "x"}])
    assert events[-1].data["model"] == "claude-opus-9"


def test_no_reported_model_leaves_it_out(world):
    events, _ = turn(world, [{"say": "x"}])
    assert "model" not in events[-1].data
