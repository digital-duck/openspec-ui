# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`openspec-ui` (the repo; the command and PyPI package are `openspec-console`): a local, single-user console over OpenSpec documents with a chat to Claude Code. Two processes: a FastAPI engine (`openspec-console serve`) and Streamlit pages (`openspec-console ui`, which only talk to the engine over HTTP via `OPENSPEC_UI_API_URL`). `README.md` is the short overview and `docs/DEV/console-design.md` section 14 is the behaviour reference (config, chat, worktrees, decisions); read it before changing user-visible behaviour.

## Commands

```bash
pip install -e '.[dev]'          # dev extras: pytest, httpx, streamlit; '.[sdk]' adds the Agent SDK runner
pytest                           # whole suite (testpaths=tests, pythonpath=tests)
pytest tests/test_chat.py::test_name   # a single test
openspec-console migrate         # create/update schema at OPENSPEC_UI_DATABASE_URL (packaged migrations; `alembic upgrade head` from the repo root does the same)
openspec-console serve [--demo]       # engine; --demo uses a scripted agent, no API calls
openspec-console ui [--port 8501]     # Streamlit pages
```

Marked tests are skipped unless opted in: `regression` needs `OPENSPEC_UI_REGRESSION=1` (reads the real store tool and checkouts), `integration` needs `OPENSPEC_UI_INTEGRATION=1` (drives the real Claude CLI and costs money).

## Architecture

- **`api.py`** is a thin HTTP layer; business rules live in services it calls: `chat.ChatService` (turns, limits, batch apply, worktree selection, permission requests), `chatlog.ChatLog` (read-only log queries), `roadmap.RoadmapTool`, `decisions.py`, `worktrees.py`, `app_settings.py`, `actions.py`/`phase.py`/`destructive.py`.
- **`agent/`**: runner abstraction (`base.py`) with `cli_runner.py` (`claude -p`) and `sdk_runner.py` (Claude Agent SDK), chosen by `OPENSPEC_UI_RUNNER` or the Settings page. `permission_server.py` surfaces permission requests to the UI. Both runners resume Claude Code's own session, so conversations survive runner/model changes.
- **`db/`**: SQLModel models and `SqlRepository`; all persistence goes through `db.repository`, with portable types only (UUID keys, UTC timestamps, JSON columns). Schema changes need an Alembic migration in `migrations/`.
- **`ui/`**: Streamlit multipage app (`app.py` -> `console_page`, `chat_log_page`, `settings_page`); `client.py` is the HTTP client, `chat_panel.py` the sidebar chat.
- **Repo/roadmap data is not in the DB.** Repos come from the external `openspec-store` command (dependency; configurable via `OPENSPEC_UI_STORE_COMMAND` / `OPENSPEC_UI_STORE_DIR`). Roadmaps are written to `openspec/roadmap.graph.yaml` in the target repo; decisions live in the target repo's `openspec/decisions.yaml` (file is the record). Settings choices live in `~/openspec/openspec-ui.settings.yaml`.
- The engine tracks running turns in memory (limits, per-folder exclusion, Accept All); a restart clears them.
- This repo itself uses OpenSpec (`openspec/`, `store: ui` in `openspec/config.yaml`); use the `graph-store`/`openspec-*` skills for changes and specs here.

## Testing notes

Tests use fakes rather than real agents: `tests/agent_fakes.py`, `roadmap_stub.py`, `git_repos.py`, `clone_world.py`, `chat_helpers.py`. Prefer extending these over mocking ad hoc.

## Conventions

- Commit directly to `main` (solo developer, no feature branches).
- Database files live outside git (`~/openspec/data`).
- Markdown: no hard line wraps; one paragraph or list item per line.
