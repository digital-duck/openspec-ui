"""`openspec-ui` command line: same service layer as the HTTP API, no UI needed."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from typing import Callable, Optional, Sequence

from .api import decision_out, run_out
from .audit import reindex_change
from .engine import Engine, GateError
from .trace import render_trace


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="openspec-ui", description="Audit and approval console over OpenSpec")
    sub = p.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="start the HTTP API on the configured loopback address")
    sv.add_argument("--demo", action="store_true", help="use a scripted demo agent instead of Claude Code (no API calls)")
    u = sub.add_parser("ui", help="start the Streamlit pages (engine must be running)")
    u.add_argument("--port", type=int, default=8501)
    sub.add_parser("runs", help="list runs")
    n = sub.add_parser("new", help="start a run for a change"); n.add_argument("change"); n.add_argument("--intent", default=None)
    for name in ("advance", "status", "trace", "reindex"):
        s = sub.add_parser(name); s.add_argument("run")
    d = sub.add_parser("decide", help="decide the pending gate")
    d.add_argument("run"); d.add_argument("gate"); d.add_argument("type", choices=["approve", "request_changes"])
    d.add_argument("--comment", default=None); d.add_argument("--user", default=None)
    a = sub.add_parser("answer", help="answer the agent's question")
    a.add_argument("run"); a.add_argument("text"); a.add_argument("--user", default=None)
    return p


def _show(out, obj) -> None:
    print(json.dumps(obj, indent=2), file=out)


def ui_command(settings, port: int) -> tuple[list[str], dict[str, str]]:
    """The `streamlit run` invocation for the console, bound to loopback."""
    import os
    from pathlib import Path

    app = Path(__file__).parent / "ui" / "app.py"
    argv = [sys.executable, "-m", "streamlit", "run", str(app),
            "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless", "true",
            "--browser.gatherUsageStats", "false"]
    return argv, {**os.environ, "OPENSPEC_UI_API_URL": settings.api_url}


def main(argv: Optional[Sequence[str]] = None, engine_factory: Optional[Callable[[], Engine]] = None, out=None) -> int:
    out = out or sys.stdout
    args = _parser().parse_args(argv)

    if args.cmd == "ui":
        import subprocess

        from .config import load_settings

        argv_, env = ui_command(load_settings(), args.port)
        return subprocess.call(argv_, env=env)

    if args.cmd == "serve":
        import uvicorn

        from .api import create_app
        from .wiring import build_engine

        if args.demo:
            from .demo import DemoRunner, demo_chat
            runner = DemoRunner()
            engine = build_engine(runner_factory=lambda: runner)
            chat = demo_chat(engine)
        else:
            engine = (engine_factory or build_engine)()
            chat = None
        s = engine.settings
        uvicorn.run(create_app(engine, chat), host=s.bind_host, port=s.bind_port)
        return 0

    from .wiring import build_engine

    engine = (engine_factory or build_engine)()
    try:
        if args.cmd == "runs":
            _show(out, [run_out(r) for r in engine.repo.list_runs(engine.settings.workspace_id)])
        elif args.cmd == "new":
            _show(out, run_out(engine.create_run(args.change, args.intent)))
        elif args.cmd == "advance":
            _show(out, run_out(asyncio.run(engine.advance(uuid.UUID(args.run)))))
        elif args.cmd == "status":
            _show(out, run_out(engine.get_run(uuid.UUID(args.run))))
        elif args.cmd == "trace":
            _show(out, render_trace(engine.repo.list_events(uuid.UUID(args.run))))
        elif args.cmd == "decide":
            _show(out, decision_out(engine.submit_decision(uuid.UUID(args.run), args.gate, args.type, args.comment, args.user)))
        elif args.cmd == "answer":
            _show(out, decision_out(engine.answer_question(uuid.UUID(args.run), args.text, args.user)))
        elif args.cmd == "reindex":
            from pathlib import Path
            r = engine.get_run(uuid.UUID(args.run))
            _show(out, reindex_change(engine.repo, Path(r.worktree_path) / "openspec" / "changes" / r.change_name).__dict__)
    except GateError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
