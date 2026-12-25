"""`openspec-console` command line: start the engine and the Console."""

from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="openspec-console", description="A console beside your OpenSpec documents, for work with Claude Code")
    sub = p.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="start the HTTP API on the configured loopback address")
    sv.add_argument("--demo", action="store_true", help="use a scripted demo agent instead of Claude Code (no API calls)")
    sub.add_parser("migrate", help="create or update the database schema at OPENSPEC_UI_DATABASE_URL")
    u = sub.add_parser("ui", help="start the Streamlit pages (engine must be running)")
    u.add_argument("--port", type=int, default=8501)
    return p


def ui_command(settings, port: int) -> tuple[list[str], dict[str, str]]:
    """The `streamlit run` invocation for the console, bound to loopback."""
    import os
    from pathlib import Path

    app = Path(__file__).parent / "ui" / "app.py"
    argv = [sys.executable, "-m", "streamlit", "run", str(app),
            "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless", "true",
            "--browser.gatherUsageStats", "false"]
    return argv, {**os.environ, "OPENSPEC_UI_API_URL": settings.api_url}


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    from .config import load_settings

    settings = load_settings()
    if args.cmd == "migrate":
        from .db.migrate import upgrade

        print(upgrade(settings))
        return 0
    if args.cmd == "ui":
        import subprocess

        argv_, env = ui_command(settings, args.port)
        return subprocess.call(argv_, env=env)

    import uvicorn

    from .api import create_app
    from .db.repository import SqlRepository
    from .db.session import make_engine

    from .db.migrate import SchemaError, ensure_current

    try:
        ensure_current(settings)  # a schema change is the developer's decision: stop, do not migrate
    except SchemaError as e:
        print(f"openspec-console: {e}", file=sys.stderr)
        return 1
    repo = SqlRepository(make_engine(settings))
    chat = None
    if args.demo:
        from .demo import demo_chat
        chat = demo_chat(repo, settings)
    uvicorn.run(create_app(repo, settings, chat), host=settings.bind_host, port=settings.bind_port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
