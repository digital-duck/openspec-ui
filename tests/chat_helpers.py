"""A Console world for tests: the stub `graph-store`, a migrated log and a scripted agent."""
import time
from dataclasses import replace

from fastapi.testclient import TestClient
from sqlmodel import SQLModel

import roadmap_stub as stub
from helpers import happy_runner, make_target_repo, settings_for
from openspec_ui.agent.base import FakeAgent
from openspec_ui.api import create_app
from openspec_ui.chat import ChatService
from openspec_ui.db.repository import SqlRepository
from openspec_ui.db.session import make_engine
from openspec_ui.engine import Engine
from openspec_ui.roadmap import RoadmapTool
from openspec_ui.runner.events import AgentEvent, EventKind


def say(text):
    return AgentEvent(EventKind.MESSAGE, {"text": text})


def usage(**counts):
    return AgentEvent(EventKind.FINISHED, {"usage": counts})


class World:
    def __init__(self, tmp_path, turns=(), sign_in=lambda: None):
        self.base = tmp_path / "stores"
        self.base.mkdir(exist_ok=True)
        stub.make_store(self.base)
        self.settings = replace(settings_for(tmp_path, make_target_repo(tmp_path)), graph_store_binary=stub.graph_store(self.base))
        db = make_engine(self.settings)
        SQLModel.metadata.create_all(db)
        self.repo = SqlRepository(db)
        self.agent = FakeAgent(list(turns))
        self.sign_in = sign_in
        self.start()

    def start(self):
        """A fresh engine on the same database and files; what was only in memory is gone."""
        roadmaps = RoadmapTool(self.settings.graph_store_binary)
        self.chat = ChatService(self.repo, self.settings, roadmaps, runner_factory=lambda: self.agent, sign_in=self.sign_in)
        self.app = create_app(Engine(self.repo, self.settings, happy_runner), self.chat)
        self.http = TestClient(self.app)
        self.http.__enter__()  # one event loop for the whole test, so turns keep running between requests

    def stop(self):
        self.http.__exit__(None, None, None)

    def view(self, repo="demo", **params):
        r = self.http.get("/chat", params={"repo": repo, **params})
        assert r.status_code == 200, r.text
        return r.json()

    def send(self, message="hello", repo="demo", change=None):
        return self.http.post("/chat/send", json={"repo": repo, "message": message, "change": change})

    def post(self, path, **body):
        return self.http.post(f"/chat/{path}", json={"repo": "demo", **body})

    def wait(self, until=lambda view: not view["running"], repo="demo", **params):
        end = time.monotonic() + 20
        while time.monotonic() < end:
            view = self.view(repo, **params)
            if until(view):
                return view
            time.sleep(0.02)
        raise AssertionError(f"timed out: {self.view(repo, **params)}")

    def waiting(self):
        return self.wait(lambda v: v["pending"])["pending"][0]


def kinds(view):
    return [e["kind"] for e in view["events"]]
