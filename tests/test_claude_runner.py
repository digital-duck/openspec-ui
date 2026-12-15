"""ClaudeCodeRunner against a stand-in `claude` script (no network, no real CLI)."""

import asyncio
import json
import stat
from pathlib import Path

from openspec_ui.runner.claude_code import ClaudeCodeRunner
from openspec_ui.runner.events import EventKind

FIX = Path(__file__).parent / "fixtures" / "claude"


def make_fake_claude(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake-claude"
    script.write_text("#!/usr/bin/env python3\nimport sys, json, time, pathlib\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def replay(fixture: str) -> str:
    return f"""
pathlib.Path('args.json').write_text(json.dumps(sys.argv[1:]))
sys.stdout.write(pathlib.Path({str(FIX / fixture)!r}).read_text())
"""


async def collect(it):
    return [e async for e in it]


def test_replays_question_turn_and_records_args(tmp_path):
    work = tmp_path / "w"; work.mkdir()
    runner = ClaudeCodeRunner(binary=make_fake_claude(tmp_path, replay("turn2.jsonl")))
    evs = asyncio.run(collect(runner.run_turn(work, "do it")))
    assert [e.kind for e in evs] == [EventKind.FILE_EDIT, EventKind.QUESTION, EventKind.FINISHED]
    args = json.loads((work / "args.json").read_text())
    assert args[0] == "-p" and "--resume" not in args
    assert "--dangerously-skip-permissions" not in args and "bypassPermissions" not in args
    assert args[args.index("--permission-prompts") + 1] == "none"
    assert "Bash" not in args[args.index("--tools") + 1]


def test_resume_passes_session_id(tmp_path):
    work = tmp_path / "w"; work.mkdir()
    runner = ClaudeCodeRunner(binary=make_fake_claude(tmp_path, replay("turn3.jsonl")))
    evs = asyncio.run(collect(runner.run_turn(work, "casual", session_id="abc")))
    args = json.loads((work / "args.json").read_text())
    assert args[args.index("--resume") + 1] == "abc"
    assert evs[-1].data["status"] == "done"


def test_extra_allowed_tool_patterns_enable_the_tool(tmp_path):
    r = ClaudeCodeRunner(extra_allowed_tools=["Bash(pytest *)"])
    cmd = r.build_command("p", None)
    assert "Bash" in cmd[cmd.index("--tools") + 1].split(",")
    assert "Bash(pytest *)" in cmd[cmd.index("--allowedTools") + 1]


def test_malformed_output_does_not_crash_the_run(tmp_path):
    work = tmp_path / "w"; work.mkdir()
    body = replay("turn1.jsonl").replace("sys.stdout.write(", "sys.stdout.write('garbage line\\n'); sys.stdout.write(")
    runner = ClaudeCodeRunner(binary=make_fake_claude(tmp_path, body))
    evs = asyncio.run(collect(runner.run_turn(work, "p")))
    assert evs[0].kind is EventKind.ERROR and evs[0].data["raw"] == "garbage line"
    assert evs[-1].kind is EventKind.FINISHED and evs[-1].data["status"] == "done"


def test_crash_without_result_reports_error(tmp_path):
    work = tmp_path / "w"; work.mkdir()
    runner = ClaudeCodeRunner(binary=make_fake_claude(tmp_path, "sys.stderr.write('boom'); sys.exit(3)\n"))
    evs = asyncio.run(collect(runner.run_turn(work, "p")))
    assert [e.kind for e in evs] == [EventKind.ERROR, EventKind.FINISHED]
    assert "code 3" in evs[0].data["reason"] and evs[0].data["stderr"] == "boom"
    assert evs[1].data["status"] == "error"


def test_missing_binary(tmp_path):
    runner = ClaudeCodeRunner(binary=str(tmp_path / "nope"))
    evs = asyncio.run(collect(runner.run_turn(tmp_path, "p")))
    assert evs[0].kind is EventKind.ERROR and evs[-1].data["status"] == "error"


def test_cancel_keeps_events_so_far(tmp_path):
    work = tmp_path / "w"; work.mkdir()
    body = """
print(json.dumps({"type":"assistant","session_id":"s1","message":{"content":[{"type":"text","text":"working"}]}}), flush=True)
time.sleep(30)
"""
    runner = ClaudeCodeRunner(binary=make_fake_claude(tmp_path, body))

    async def go():
        evs = []
        async for e in runner.run_turn(work, "p"):
            evs.append(e)
            if e.kind is EventKind.MESSAGE:
                await runner.cancel()
        return evs

    evs = asyncio.run(asyncio.wait_for(go(), 15))
    assert evs[0].data["text"] == "working"
    assert evs[-1].kind is EventKind.FINISHED and evs[-1].data["status"] == "cancelled"
    assert evs[-1].data["session_id"] == "s1"
