# openspec-ui

An audit and approval console over [OpenSpec](https://github.com/Fission-AI/OpenSpec) for Claude Code work.
**U** = you, the coding agent. **I** = me, the human developer. **OpenSpec** is the auditable artifact layer between human and coding agent;
openspec-ui adds mandatory, recorded human decision checkpoints so agent-assisted coding stays reviewable.

Status: v1 proof of concept (engine only, no UI yet). Walkthrough: `docs/DEV/demo-script.md`. Single-user, local only. See `openspec/changes/` for the current plan.

## Quick start

Requirements: Python 3.10+, git. (The `openspec` and `claude` CLIs are needed once the engine runs agents.)

```bash
git clone <this-repo> openspec-ui
cd openspec-ui
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'     # '.[ui]' if you only need the console
pytest
```

## Configuration

Set via environment variables (all optional):

| Variable | Default | Meaning |
|---|---|---|
| `OPENSPEC_UI_DATABASE_URL` | `sqlite:///./openspec-ui.db` | Storage backend |
| `OPENSPEC_UI_TARGET_REPO` | `.` | Repository the agent works on |
| `OPENSPEC_UI_TEST_COMMAND` | `pytest` | Command run for test evidence |
| `OPENSPEC_UI_BIND_HOST` | `127.0.0.1` | Loopback only in v1 |
| `OPENSPEC_UI_BIND_PORT` | `8000` | API port |

The database file may contain code diffs and agent traces. It is git-ignored; do not commit it.

## Database

```bash
alembic upgrade head   # create or update the schema at OPENSPEC_UI_DATABASE_URL
```

All persistence goes through `openspec_ui.db.repository`; models use only portable types
(UUID keys, UTC timestamps, JSON columns), so an enterprise database is a URL change.

## Usage

```bash
openspec-ui new <change> --intent "..."   # start a run (creates an isolated git worktree)
openspec-ui advance <run>                  # agent works until the next human checkpoint
openspec-ui decide <run> <gate> approve|request_changes --comment "..."
openspec-ui answer <run> "..."             # reply to an agent question
openspec-ui trace <run>                    # ordered agent messages/actions with commit SHAs
openspec-ui serve                          # HTTP API on 127.0.0.1 only
openspec-ui serve --demo                   # same, with a scripted demo agent (no API calls)
openspec-ui ui                             # Streamlit review console on http://127.0.0.1:8501
```

Gates: `proposal`, `design`, `tasks`, `before_apply`, `after_tests`. Every decision is committed as a file under
`openspec/changes/<change>/decisions/` on the run's branch; the database is only an index.

## Review console (Streamlit)

A thin client of the engine API: it renders what the agent produced, collects your decision, and nothing else.
Start the engine, then the console, in two terminals:

```bash
openspec-ui serve --demo     # or without --demo to use Claude Code
openspec-ui ui               # opens http://127.0.0.1:8501
```

The console reads `OPENSPEC_UI_API_URL` (default: the engine's loopback address). From the sidebar you start a run,
then at every checkpoint you see the artifacts (or, after tests, the test result and code diff), write a comment,
and approve or request changes. Agent questions appear as a card with the agent's options. A "Details" selector
shows the trace, decision history, artifacts and diff. `--demo` rehearses the full flow, including a question and a
revision, with no API calls.
