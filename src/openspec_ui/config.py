"""Local configuration, read from environment variables.

Everything is local to the developer's machine: no external services,
no shared store. Defaults are safe for a single-user demo.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ENV_PREFIX = "OPENSPEC_UI_"


def expand_database_url(url: str) -> str:
    """`~` in a SQLite file URL means the home folder."""
    head, tilde, rest = url.partition(":///~")
    return f"{head}:///{Path('~').expanduser()}{rest}" if tilde else url


@dataclass(frozen=True)
class Settings:
    # Database URL; the only place the storage backend is chosen.
    database_url: str = "sqlite:///~/openspec/openspec-ui.sqlite3"
    # Repository the agent works on (its openspec/ directory is canonical).
    target_repo: Path = Path(".")
    # Where per-run git worktrees live (outside the target repo, so it stays clean).
    worktree_dir: Path = Path("~/.local/share/openspec-ui/worktrees")
    # Command run after apply to produce test evidence (e.g. "pytest" or "npm test").
    test_command: str = "pytest"
    # How the Console runs the agent: "cli" (`claude -p`) or "sdk" (the Claude Agent SDK).
    runner: str = "cli"
    # The command that lists repos and writes roadmaps (graph-store); used by the Console.
    graph_store_binary: str = "graph-store"
    # v1 is single-user and local: bind to loopback only.
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    # Where UI clients reach the engine API (the Streamlit console uses this).
    api_url: str = "http://127.0.0.1:8000"
    # Single-user defaults; carried on records so v2 can add real users.
    user_id: str = "local"
    workspace_id: str = "default"


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Build Settings from OPENSPEC_UI_* variables, falling back to defaults."""
    source = os.environ if env is None else env
    defaults = Settings()

    def get(name: str, default: str) -> str:
        return source.get(ENV_PREFIX + name, default)

    host = get("BIND_HOST", defaults.bind_host)
    port = int(get("BIND_PORT", str(defaults.bind_port)))
    return Settings(
        api_url=get("API_URL", f"http://{host}:{port}"),
        database_url=expand_database_url(get("DATABASE_URL", defaults.database_url)),
        runner=get("RUNNER", defaults.runner).strip().lower(),
        target_repo=Path(get("TARGET_REPO", str(defaults.target_repo))),
        worktree_dir=Path(get("WORKTREE_DIR", str(defaults.worktree_dir))).expanduser(),
        test_command=get("TEST_COMMAND", defaults.test_command),
        graph_store_binary=get("GRAPH_STORE", defaults.graph_store_binary),
        bind_host=host,
        bind_port=port,
        user_id=get("USER_ID", defaults.user_id),
        workspace_id=get("WORKSPACE_ID", defaults.workspace_id),
    )
