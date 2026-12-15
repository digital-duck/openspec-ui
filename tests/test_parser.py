import json
from pathlib import Path

from openspec_ui.runner.events import EventKind
from openspec_ui.runner.parser import parse_line, session_id_of

FIX = Path(__file__).parent / "fixtures" / "claude"


def events(name):
    out = []
    for line in (FIX / name).read_text().splitlines():
        out.extend(parse_line(line))
    return out


def test_done_turn():
    evs = events("turn1.jsonl")
    assert [e.kind for e in evs] == [EventKind.FINISHED]
    assert evs[0].data["status"] == "done"
    assert evs[0].data["session_id"]


def test_file_edit_then_question_in_order():
    evs = events("turn2.jsonl")
    assert [e.kind for e in evs] == [EventKind.FILE_EDIT, EventKind.QUESTION, EventKind.FINISHED]
    assert evs[0].data["tool"] == "Write" and evs[0].data["path"].endswith("hello.txt")
    assert evs[1].data["options"] == ["formal", "casual"]
    assert evs[2].data["status"] == "needs_answer"


def test_resumed_turn_keeps_session():
    t2 = events("turn2.jsonl")[-1].data["session_id"]
    t3 = events("turn3.jsonl")
    assert t3[-1].data["status"] == "done"
    assert t3[-1].data["session_id"] == t2


def test_plain_tool_and_message_blocks():
    line = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "looking"},
        {"type": "tool_use", "name": "Read", "input": {"file_path": "a"}},
    ]}})
    kinds = [e.kind for e in parse_line(line)]
    assert kinds == [EventKind.MESSAGE, EventKind.TOOL_CALL]


def test_malformed_output_becomes_error_event():
    evs = parse_line("this is not json {")
    assert len(evs) == 1 and evs[0].kind is EventKind.ERROR
    assert evs[0].data["raw"] == "this is not json {"


def test_blank_and_noise_lines_ignored():
    assert parse_line("   ") == []
    assert parse_line(json.dumps({"type": "rate_limit_event"})) == []
    assert parse_line("[1,2]")[0].kind is EventKind.ERROR


def test_missing_structured_result_is_error():
    line = json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": "s", "result": "text only"})
    kinds = [e.kind for e in parse_line(line)]
    assert kinds == [EventKind.ERROR, EventKind.FINISHED]


def test_agent_error_result():
    line = json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "session_id": "s"})
    evs = parse_line(line)
    assert evs[-1].data["status"] == "error"


def test_session_id_of():
    assert session_id_of('{"session_id": "x"}') == "x"
    assert session_id_of("nope") is None
