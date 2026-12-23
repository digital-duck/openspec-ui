"""The limits on running turns, with the service called directly and a fake `graph-store` that knows several repos."""
import asyncio
import os
from dataclasses import replace

import pytest
from sqlmodel import SQLModel

from helpers import settings_for
from openspec_ui.agent.base import FakeAgent
from openspec_ui.chat import ChatBusy, ChatError, ChatService
from openspec_ui.config import load_settings
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine

BLOCK = [("ask", "Bash", {"command": "wait"})]  # a turn that waits for an answer


class Roadmaps:
    def __init__(self, tmp_path, folders):
        self.folders = {r: str(p) for r, p in folders.items()}
        self.tmp = tmp_path

    def store(self, repo):
        root = self.tmp / "store" / repo
        (root / "openspec").mkdir(parents=True, exist_ok=True)
        return {"id": repo, "store": str(root), "path": self.folders[repo], "missing": False, "url": None}

    def refresh(self, repo):
        pass


class Boom(FakeAgent):
    async def run_turn(self, request, ask):
        raise RuntimeError("boom")
        yield


def service(tmp_path, folders, limit=3, make=lambda: FakeAgent([list(BLOCK)])):
    settings = replace(settings_for(tmp_path), max_turns=limit)
    db = make_engine(settings)
    SQLModel.metadata.create_all(db)
    repo = SqlRepository(db)
    return ChatService(repo, settings, Roadmaps(tmp_path, folders), runner_factory=make, sign_in=lambda: None), repo


def folders(tmp_path, *names):
    out = {}
    for n in names:
        out[n] = tmp_path / "code" / n
        out[n].mkdir(parents=True)
    return out


def run(coro):
    return asyncio.run(coro)


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_the_default_is_three_and_a_bad_value_is_refused():
    assert load_settings({}).max_turns == 3
    assert load_settings({"OPENSPEC_UI_MAX_TURNS": "5"}).max_turns == 5
    for bad in ("0", "-1", "two", "", "1.5"):
        with pytest.raises(ValueError, match="OPENSPEC_UI_MAX_TURNS"):
            load_settings({"OPENSPEC_UI_MAX_TURNS": bad})


def test_a_turn_over_the_limit_is_refused_and_not_logged(tmp_path):
    async def go():
        chat, repo = service(tmp_path, folders(tmp_path, "a", "b", "c"), limit=2)
        await chat.send("a", "hi")
        await chat.send("b", "hi")
        await settle()
        with pytest.raises(ChatBusy) as e:
            await chat.send("c", "hi")
        assert "'a' (waiting for an answer)" in str(e.value) and "'b'" in str(e.value) and "limit is 2" in str(e.value)
        assert repo.open_chat("default", "c") is None  # nothing logged, no conversation
        await chat.shutdown()

    run(go())


def test_a_slot_frees_when_a_turn_ends_is_stopped_or_fails(tmp_path):
    async def go():
        chat, _ = service(tmp_path, folders(tmp_path, "a", "b"), limit=1)
        await chat.send("a", "hi")
        await settle()
        with pytest.raises(ChatBusy):
            await chat.send("b", "hi")
        await chat.stop("a")  # stopped
        await chat._repos["a"].task
        await chat.send("b", "hi")
        await settle()
        ask_id = next(iter(chat._repos["b"].pending))
        chat.answer("b", ask_id, "once")  # finished
        await chat._repos["b"].task
        chat._factory = lambda: Boom([])
        await chat.send("a", "hi")  # failed
        await chat._repos["a"].task
        chat._factory = lambda: FakeAgent([list(BLOCK)])
        await chat.send("b", "hi")
        await chat.shutdown()

    run(go())


def test_a_refused_sign_in_does_not_hold_a_slot(tmp_path):
    async def go():
        chat, _ = service(tmp_path, folders(tmp_path, "a", "b"), limit=1)
        chat._sign_in = lambda: "not signed in"
        with pytest.raises(ChatError, match="not signed in"):
            await chat.send("a", "hi")
        chat._sign_in = lambda: None
        await chat.send("b", "hi")
        await chat.shutdown()

    run(go())


def test_two_sends_at_once_start_exactly_one(tmp_path):
    async def go():
        chat, _ = service(tmp_path, folders(tmp_path, "a", "b"), limit=1)
        results = await asyncio.gather(chat.send("a", "hi"), chat.send("b", "hi"), return_exceptions=True)
        assert sum(isinstance(r, ChatBusy) for r in results) == 1 and sum(isinstance(r, dict) for r in results) == 1
        await chat.shutdown()

    run(go())


def test_a_queue_holds_one_slot_for_its_whole_run(tmp_path):
    async def go():
        chat, _ = service(tmp_path, folders(tmp_path, "a", "b"), limit=1)
        (tmp_path / "store" / "a" / "openspec" / "changes" / "x").mkdir(parents=True)
        (tmp_path / "store" / "a" / "openspec" / "changes" / "x" / "tasks.md").write_text("- [ ] one\n")
        chat.roadmaps.read = lambda repo: {"generated": True, "roadmap": {"changes": [{"change": "x", "state": "active"}]}}
        await chat.apply_many("a", ["x"])
        with pytest.raises(ChatBusy, match="'a'"):
            await chat.send("b", "hi")
        await chat.shutdown()

    run(go())


def test_the_same_folder_under_two_names_is_refused(tmp_path):
    async def go():
        f = folders(tmp_path, "one")
        chat, repo = service(tmp_path, {"a": f["one"], "b": f["one"]})
        await chat.send("a", "hi")
        with pytest.raises(ChatBusy, match="in use by 'a'"):
            await chat.send("b", "hi")
        assert repo.open_chat("default", "b") is None
        await chat.shutdown()

    run(go())


def test_a_subfolder_a_parent_and_a_link_count_as_the_same_folder(tmp_path):
    async def go():
        f = folders(tmp_path, "one")
        sub = f["one"] / "sub"
        sub.mkdir()
        link = tmp_path / "link"
        os.symlink(f["one"], link)
        for first, second in ((f["one"], sub), (sub, f["one"]), (f["one"], link)):
            chat, _ = service(tmp_path, {"a": first, "b": second})
            await chat.send("a", "hi")
            with pytest.raises(ChatBusy, match="in use by 'a'"):
                await chat.send("b", "hi")
            await chat.shutdown()

    run(go())


def test_separate_folders_run_together(tmp_path):
    async def go():
        chat, _ = service(tmp_path, folders(tmp_path, "a", "b"))
        await chat.send("a", "hi")
        await chat.send("b", "hi")  # "a" is not a prefix of "b"; names that merely start alike are separate folders
        await chat.shutdown()

    run(go())


def test_a_folder_frees_when_the_turn_ends(tmp_path):
    async def go():
        f = folders(tmp_path, "one")
        chat, _ = service(tmp_path, {"a": f["one"], "b": f["one"]})
        await chat.send("a", "hi")
        await settle()
        await chat.stop("a")
        await chat._repos["a"].task
        await chat.send("b", "hi")
        await chat.shutdown()

    run(go())
