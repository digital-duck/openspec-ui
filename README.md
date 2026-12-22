# openspec-ui

An audit and approval console over [OpenSpec](https://github.com/Fission-AI/OpenSpec) for Claude Code work.
**U** = you, the coding agent. **I** = me, the human developer. **OpenSpec** is the auditable artifact layer between human and coding agent;
openspec-ui adds mandatory, recorded human decision checkpoints so agent-assisted coding stays reviewable.

Status: v1 proof of concept: the **Console** (roadmap, documents and an agent chat). The older gated workflow is still in the CLI
and API, walked through in `docs/DEV/demo-script.md`. Single-user, local only. See `openspec/changes/` for the current plan.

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
| `OPENSPEC_UI_DATABASE_URL` | `sqlite:///~/openspec/openspec-ui.sqlite3` | Storage backend |
| `OPENSPEC_UI_TARGET_REPO` | `.` | Repository the agent works on |
| `OPENSPEC_UI_TEST_COMMAND` | `pytest` | Command run for test evidence |
| `OPENSPEC_UI_RUNNER` | `cli` | How the Console runs the agent: `cli` (`claude -p`) or `sdk` (Claude Agent SDK) |
| `OPENSPEC_UI_GRAPH_STORE` | `graph-store` | Command that lists repos and writes roadmaps (Console) |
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
openspec-ui ui                             # the Console on http://127.0.0.1:8501
```

## Console

One page for a repo that uses OpenSpec: milestone progress, specs, changes and their documents, with a chat with Claude Code
beside them. It needs the `openspec` and `claude` CLIs, signed in, and a current
[`graph-store`](https://github.com/digital-duck/graph-store), all on the machine where the engine runs:

```bash
pip install -e ~/openspec/graph-store/graph_store     # or set OPENSPEC_UI_GRAPH_STORE to the command's path
graph-store register ~/openspec/openspec-ui           # once per repo: a folder, or a git URL to clone
cd ~/openspec/openspec-ui                             # `alembic` needs this folder
alembic upgrade head                                  # once, and after schema updates
openspec-ui serve                                     # in one terminal
openspec-ui ui                                        # in another, then open http://127.0.0.1:8501
```

The page reads `OPENSPEC_UI_API_URL` (default: the engine's loopback address).

Only repos registered with `graph-store` can be picked. One with no code folder recorded (`graph-store locations` shows
which) can be browsed, but its chat is off.

- The sidebar holds the controls and three views: **Milestones** (with unplanned changes), **Specs** and **Changes**. The
  last two list each entry with its state and show the picked one's `.md` documents, a change's proposal, design and tasks in tabs.
  Views and entries are links, so the address bar can be bookmarked (`/roadmap?repo=ui&view=changes&item=add-roadmap-page`).
- **Refresh** writes `openspec/roadmap.graph.yaml` in the
  OpenSpec root that holds the repo's specs; opening the page only reads.
- **Snapshot** also keeps a dated, named copy in `openspec/roadmaps/`, never overwritten.
- Milestones come from `openspec/milestones.yaml`, which you write:

  ```yaml
  milestones:
    - id: mvp-1
      goal: A human can review every agent checkpoint
      must: [add-checkpoint-engine, {change: add-review-console, size: M}]
      optional: [{change: add-graph-view, size: L}]
  ```

  A `must` item counts as done only when its change is archived.
- Nothing is committed for you, and nothing about a roadmap is stored in the database.

### The chat

- The agent works **in your own checkout**, not a copy, with the repo's OpenSpec store, using your Claude Code settings,
  skills and `CLAUDE.md`. Type a message or a skill such as `/openspec-explore`. Git is your undo.
- It runs on your Claude Code **subscription sign-in**; API key variables are not passed to it.
- The top line names the change picked in the **Changes** view and its phase: explore, design, build or archive. Both are
  sent with each message. In the other views no change is selected. The phase blocks nothing.
- **Permissions:** what your settings already allow runs. Anything else is shown in full with **Allow once**, **Allow for
  this session** (that tool with that command or file) or **Deny**, and waits for you. The agent's questions appear the same way.
- **Stop** ends a turn and denies what was waiting. Each repo keeps one conversation, also across engine restarts, until
  **New conversation**. A restart denies what was waiting.
- **The log** (the database) records messages, actions, your answers, and each turn's time and token counts. It does not
  hold hidden reasoning. After each turn the page is refreshed, which rewrites `roadmap.graph.yaml`.
- The Console has no git buttons. The agent can commit or push if you ask, with your own git setup and permissions.
- An agent you allow to run `curl` could call the engine on this machine. Read a command before allowing it.
- If a turn fails naming the model, check `ANTHROPIC_MODEL` in the shell that runs the engine: it overrides your settings.

**Agent SDK** instead of `claude -p` (same behaviour):

```bash
pip install -e '.[sdk]'
OPENSPEC_UI_RUNNER=sdk openspec-ui serve
```

## Gates

Gates: `proposal`, `design`, `tasks`, `before_apply`, `after_tests`. Every decision is committed as a file under
`openspec/changes/<change>/decisions/` on the run's branch; the database is only an index.
