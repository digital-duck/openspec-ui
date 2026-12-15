"""Build a ready-to-use Engine from Settings (real Claude Code runner by default)."""

from __future__ import annotations

import shlex
from typing import Callable, Optional

from .config import Settings, load_settings
from .db.repository import SqlRepository
from .db.session import make_engine
from .engine import Engine
from .runner.base import AgentRunner
from .runner.claude_code import ClaudeCodeRunner


def default_runner_factory(settings: Settings) -> Callable[[], AgentRunner]:
    # The agent may call `openspec` and the repo's own test command; everything else
    # beyond file tools is denied (no bypass-permissions mode, design D6).
    allowed = ["Bash(openspec *)", f"Bash({settings.test_command})"]
    return lambda: ClaudeCodeRunner(extra_allowed_tools=allowed)


def build_engine(
    settings: Optional[Settings] = None, runner_factory: Optional[Callable[[], AgentRunner]] = None
) -> Engine:
    settings = settings or load_settings()
    repo = SqlRepository(make_engine(settings))
    engine = Engine(repo, settings, runner_factory or default_runner_factory(settings))
    engine.recover()
    return engine
