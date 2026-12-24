"""A Console world whose repo was cloned from a URL, so that its changes have worktrees; every turn gets an agent of its own."""
from pathlib import Path

import chat_helpers as h
import git_repos as g
from openspec_ui import worktrees as wt
from openspec_ui.agent.base import FakeAgent

ASK = ("ask", "Bash", {"command": "slow"})


class CloneWorld(h.World):
    def __init__(self, tmp_path, turns=(), changes=("add-a", "add-b", "add-c"), **kw):
        self.scripts, self.agents = list(turns), []
        self.tmp = tmp_path
        super().__init__(tmp_path, **kw)
        self.worktree_dir = self.settings.worktree_dir
        self.code = g.make_clone(tmp_path, self.worktree_dir)
        (self.base / "code.path").write_text(str(self.code))
        self.changes = self.base / "demo" / "openspec" / "changes"
        for name in changes:
            self.change(name)
        self.refresh()

    def start(self):
        super().start()
        self.chat._factory = self._agent

    def _agent(self):
        self.agents.append(FakeAgent([self.scripts.pop(0) if self.scripts else []]))
        return self.agents[-1]

    def change(self, name, tasks="- [ ] one\n", spec=None):
        (self.changes / name).mkdir(parents=True, exist_ok=True)
        (self.changes / name / "tasks.md").write_text(tasks)
        if spec:
            (self.changes / name / "specs" / spec).mkdir(parents=True)
            (self.changes / name / "specs" / spec / "spec.md").write_text("## ADDED Requirements\n")

    def archive(self, name):
        (self.changes / "archive").mkdir(exist_ok=True)
        (self.changes / name).rename(self.changes / "archive" / f"2026-01-02-{name}")
        self.refresh()

    def refresh(self):
        assert self.http.post("/roadmap/refresh", json={"repo": "demo"}).status_code == 200

    def tree(self, change) -> Path:
        return wt.folder(self.code, self.worktree_dir, change)

    def request(self, n=-1):
        return self.agents[n].calls[0]

    def pending(self, change=None):
        params = {"change": change} if change else {}
        return self.wait(lambda v: v["pending"], **params)["pending"][0]

    def finish(self, change=None):
        return self.wait(**({"change": change} if change else {}))
