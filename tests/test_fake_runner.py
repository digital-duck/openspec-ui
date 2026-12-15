import asyncio
from pathlib import Path

from openspec_ui.runner.base import FakeRunner, done_turn, question_turn
from openspec_ui.runner.events import AgentEvent, EventKind


async def collect(it):
    return [e async for e in it]


def test_events_stream_in_order_and_session_is_threaded(tmp_path):
    runner = FakeRunner([
        question_turn("which?", ["a", "b"]),
        done_turn(AgentEvent(EventKind.MESSAGE, {"text": "ok"})),
    ])
    first = asyncio.run(collect(runner.run_turn(tmp_path, "start")))
    assert [e.kind for e in first] == [EventKind.QUESTION, EventKind.FINISHED]
    sid = first[-1].data["session_id"]
    second = asyncio.run(collect(runner.run_turn(tmp_path, "answer: a", session_id=sid)))
    assert [e.kind for e in second] == [EventKind.MESSAGE, EventKind.FINISHED]
    assert second[-1].data["session_id"] == sid
    assert runner.calls[1]["session_id"] == sid and runner.calls[1]["prompt"] == "answer: a"


def test_events_are_available_while_running(tmp_path):
    runner = FakeRunner([done_turn(AgentEvent(EventKind.MESSAGE, {"text": "1"}), AgentEvent(EventKind.MESSAGE, {"text": "2"}))])

    async def go():
        gen = runner.run_turn(tmp_path, "p")
        first = await gen.__anext__()  # consumer sees an event before the turn finishes
        rest = [e async for e in gen]
        return first, rest

    first, rest = asyncio.run(go())
    assert first.data["text"] == "1" and rest[-1].kind is EventKind.FINISHED
