# OpenSpec-Console

A local web console over [OpenSpec](https://github.com/Fission-AI/OpenSpec) for working with Claude Code over many repositories. It puts a repo's roadmap, specs and changes beside a chat with the agent, so you can read what was agreed, send the next workflow step and answer permission requests in one place. OpenSpec is the contract layer between AI agent and engineer.

Status: single-user and local only. Version 0.1.0 is on [PyPI](https://pypi.org/project/openspec-console/): `pip install openspec-console`.

> **Use it with [openspec-store](https://github.com/digital-duck/openspec-store).** The stores (specs and changes, one per repo, kept outside the code repos) are managed by `openspec-store`; this Console reads and writes them through that command, so the two are used together. It is a dependency: installing the Console installs `openspec-store`.

- **Records:** the chat's messages, the agent's actions, your permission answers, and each turn's time and token counts. The **Chat Log** page reads it back.
- **Does not:** require approval of a proposal or design; no workflow step blocks another.

![OpenSpec Console: repo controls, workflow buttons and the chat with Claude Code on the left, a change's task list on the right](https://raw.githubusercontent.com/digital-duck/openspec-console/main/docs/images/OpenSpec-UI-2026-12-22.png)

## Quick start

Requirements: Python 3.10+, git, and the `openspec` and `claude` commands (signed in). The Console runs the **`openspec-store`** command to list repos and write roadmaps; it is a dependency, so installing the Console installs it.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install openspec-console
openspec-store register ~/some/repo       # once per repo: a folder, or a git URL to clone
openspec-console migrate                  # once, and after an upgrade: creates or updates the database
openspec-console serve                    # terminal 1: the engine
openspec-console ui                       # terminal 2, then open http://127.0.0.1:8501
```

Only registered repos can be picked. One with no code folder recorded (`openspec-store locations` shows which) can be browsed, but its chat is off. `openspec-console serve --demo` runs a scripted chat with no API calls, to look at the pages without signing in. After an upgrade, `serve` stops and tells you to run `openspec-console migrate` when the database schema is older; it never migrates by itself.

The command, the PyPI package and the repo are called **`openspec-console`**; the Python package is `openspec_ui`. Another project, [`openspec-ui`](https://pypi.org/project/openspec-ui/) on PyPI (not this one), also uses the Python package name `openspec_ui`: install the two in separate virtual environments.

Names you will meet: the **command, PyPI package and GitHub repo** are `openspec-console`. The **Python package** (`openspec_ui`), the **environment variables** (`OPENSPEC_UI_*`), and the **default database and settings files** (`~/openspec/data/openspec-ui/openspec-ui.sqlite3`, `~/openspec/openspec-ui.settings.yaml`) keep the older name `ui`; they work as written. A repo's **store id** is its `store:` line in `openspec/config.yaml` if it has one, else its folder name in lower case (change it with `openspec-store register <folder> --id <id>`). This repo's own line is `store: ui`, so a clone registers as `ui` whatever its folder is called.

## Development

```bash
git clone git@github.com:digital-duck/openspec-console.git && cd openspec-console
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'     # editable, with the tests
alembic upgrade head        # from the clone; the same migrations as `openspec-console migrate`
pytest
```

## Pages

- **OpenSpec Console:** pick a **Store** (when stores live in more than one checkout), then a **Repo**. Views: **Milestones**, **Specs**, **Changes**, **Decisions**. The sidebar chat runs Claude Code in your own checkout; **Explore**, **Design**, **Apply** and **Archive** buttons are short-hand openspec commands sent to agent.
- **Chat Log:** every recorded conversation, filterable by store, repo, change and date, with search. Read-only.
- **Settings:** the runner, model, effort and turn limit in force, the store command and checkouts, and the coding agents found.

Addresses can be bookmarked: `/?store=openspec-store&repo=zinet&view=specs&item=...` (`store` is optional).

## Configuration

Environment variables, all optional, in the shell that runs the engine:

| Variable | Default | Meaning |
|---|---|---|
| `OPENSPEC_UI_STORE_COMMAND` | `openspec-store` | The store command: from `PATH`, else beside the Python that runs the engine. `graph-store` still works if installed |
| `OPENSPEC_UI_STORE_DIR` | unset | Checkouts of repo stores the command reads. Several: separate with `:` (`;` on Windows), e.g. `~/openspec/graph-store:~/openspec/openspec-store` |
| `OPENSPEC_UI_DATABASE_URL` | `sqlite:///~/openspec/data/openspec-ui/openspec-ui.sqlite3` | Storage backend |
| `OPENSPEC_UI_RUNNER` | `cli` | `cli` (`claude -p`) or `sdk` (Claude Agent SDK, `pip install -e '.[sdk]'`) |
| `OPENSPEC_UI_MAX_TURNS` | `3` | Most agent turns at once, 1 or more |
| `OPENSPEC_UI_WORKTREE_DIR` | `~/openspec/worktree` | Where repos registered by URL are cloned |
| `OPENSPEC_UI_SETTINGS_FILE` | `~/openspec/openspec-ui.settings.yaml` | Where the Settings page keeps your choices |
| `OPENSPEC_UI_BIND_HOST`, `OPENSPEC_UI_BIND_PORT`, `OPENSPEC_UI_API_URL` | `127.0.0.1`, `8001`, from host and port | Where the engine listens and the page finds it |
| `OPENSPEC_UI_USER_ID`, `OPENSPEC_UI_WORKSPACE_ID` | `local`, `default` | Stored on every record |

## Good to know

- The agent works **in your checkout**, using your Claude Code settings, subscription sign-in and `CLAUDE.md`. Git is your undo.
- Anything your settings do not allow waits for you: **Allow once**, **Allow session** or **Deny**. **Accept All** answers yes to permission requests but still stops at calls that look destructive (it reads the command's text, so it can miss things). **Sync Now**, beside it, answers one question ahead of time: Archive syncs the change's specs without asking, for a ticked batch too. Turn on both for a hands-off archive.
- The database holds your messages, the agent's replies and the commands and files it used. Keep it private and out of git. Hidden reasoning and command output are not recorded.
- Two tabs, or two instances on different ports, can share one database; they show the same conversations. The database runs in SQLite WAL mode, so `-wal` and `-shm` files sit beside it while it is open: keep the folder on a local disk, and stop the Console before copying the database.
- The Console has no git buttons; commit and push yourself, or ask the agent.

## Tests

```bash
pytest                                     # needs '.[dev]'
OPENSPEC_UI_REGRESSION=1 pytest -m regression   # real tool and checkouts, with the public `zinet` store; read-only
```

## Publish (from graph-store to openspec-store)

```bash
openspec-store publish graflang --check      # checks only, changes nothing
openspec-store publish graflang --dry-run    # checks and lists every step, changes nothing
openspec-store publish graflang              # does it
```

## More

[openspec-store](https://github.com/digital-duck/openspec-store): the companion tool that creates, registers and publishes the stores this Console shows (`register`, `publish`, `locations`, `roadmap`, the search page, the Claude Code skill).

[docs/DEV/console-design.md](https://github.com/digital-duck/openspec-console/blob/main/docs/DEV/console-design.md): the design, and section 14 "Operating reference" with the details: store command and checkouts, limits on running turns, the Settings file, the database, the chat and Apply queues, worktrees for repos cloned from a URL, and decisions.

## Related projects

- [ToruAI/openspec-ui](https://github.com/ToruAI/openspec-ui): another UI for OpenSpec, listed here for comparison. It is a separate project, not affiliated with this one.
