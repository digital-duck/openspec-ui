# openspec-ui

A local web console over [OpenSpec](https://github.com/Fission-AI/OpenSpec) for working with Claude Code. **OpenSpec** is the layer of documents between you, the developer, and the coding agent. The console puts a repo's roadmap, specs and changes beside a chat with the agent, so you can read what was agreed, send the next workflow step and answer permission requests on one page.

Status: v1 proof of concept, single-user and local only.

- **What it records:** the chat's messages, the agent's actions, your permission answers, and each turn's time and token counts. The **Chat Log** page reads it back.
- **What it does not do:** it has no required approval of a proposal or design; no workflow step blocks another.

![OpenSpec Console: repo controls, workflow buttons and the chat with Claude Code on the left, a change's task list on the right](docs/images/OpenSpec-UI-2026-12-22.png)

## Quick start

Requirements: Python 3.10+, git, the `openspec` and `claude` commands, and **`graph-store` (its `graph_store` package, required)**. The Console reads every repo's roadmap, specs and changes through the `graph-store` command, so it does not start without it. See [OpenSpec Console](#openspec-console).

```bash
git clone git@github.com:digital-duck/graph-store.git ~/openspec/graph-store   # required: provides the `graph-store` command
git clone <this-repo> openspec-ui
cd openspec-ui
python3 -m venv .venv
source .venv/bin/activate
pip install -e ~/openspec/graph-store/graph_store     # required; install it in the same environment
pip install -e '.[dev]'     # or '.[ui]' to run the console without the tests
pytest                      # needs '.[dev]'
graph-store --help          # check that the required command is on the PATH
```

## Configuration

Set via environment variables (all optional), in the shell that runs the engine:

| Variable | Default | Meaning |
|---|---|---|
| `OPENSPEC_UI_DATABASE_URL` | `sqlite:///~/openspec/data/openspec-ui/openspec-ui.sqlite3` | Storage backend |
| `OPENSPEC_UI_RUNNER` | `cli` | How the Console runs the agent: `cli` (`claude -p`) or `sdk` (Claude Agent SDK) |
| `OPENSPEC_UI_STORE_COMMAND` | `graph-store` | Command that lists repos and writes roadmaps: `graph-store`, or `openspec-store` when you switch (see [Switching](#switching-the-store-command)). The older name `OPENSPEC_UI_GRAPH_STORE` is read when this is not set |
| `OPENSPEC_UI_STORE_DIR` | unset | The checkout of repo stores that command reads, passed to it as `--store`. Unset: the command finds its own |
| `OPENSPEC_UI_BIND_HOST` | `127.0.0.1` | Loopback only in v1 |
| `OPENSPEC_UI_BIND_PORT` | `8000` | API port |
| `OPENSPEC_UI_API_URL` | from host and port | Where the page reaches the engine |
| `OPENSPEC_UI_USER_ID`, `OPENSPEC_UI_WORKSPACE_ID` | `local`, `default` | Stored on every record |
| `OPENSPEC_UI_WORKTREE_DIR` | `~/openspec/worktree` | Where `graph-store` clones repos registered by URL. Their changes get worktrees there, under `.changes/` |
| `OPENSPEC_UI_MAX_TURNS` | `3` | Most agent turns running at once across all repos; a whole number from 1. A bad value stops the engine at start. The Settings page can override it (1 to 10) |
| `OPENSPEC_UI_SETTINGS_FILE` | `~/openspec/openspec-ui.settings.yaml` | Where the Settings page keeps your choices |

### Switching the store command

The Console runs one external command to list repos and write roadmaps. Two variables choose it, so a switch from `graph-store` to `openspec-store` needs no code change:

```bash
export OPENSPEC_UI_STORE_COMMAND=openspec-store          # which command
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store      # which checkout of repo stores it reads
```

Set `OPENSPEC_UI_STORE_DIR` when you switch. Without it a command finds the checkout holding **its own** store, and the repos whose stores live in another checkout are listed with no code folder, so their chat is off. The **Settings** page shows the command, its version and the checkout in force. Unsetting both variables goes back to `graph-store`.

### Limits on running turns

- **At most `OPENSPEC_UI_MAX_TURNS` turns run at once** (default 3), counted across repos. A turn waiting for your answer, and a batch of changes being applied, each hold one slot. A further message is refused, not queued: nothing is started or logged, and the message names the busy repos and which of them are waiting for an answer. A slot frees when a turn ends, fails or is stopped.
- **One turn per code folder.** A turn is refused while another runs in the same folder under any repo name, or in a folder that contains it or lies inside it (links are followed).

Not covered: terminal `claude` sessions, a second engine on the same database, edits to the same files by hand, commits to `graph-store`, and concurrent roadmap writes. The limits live in the engine's memory, so a restart clears them.

### Settings page

The **Settings** page (the third page, in the sidebar) shows how the next turn will run and lets you change it without restarting the engine:

- **In force:** for the runner, model, effort and the number of turns at once, the value the next turn uses and where it comes from: *your choice on this page*, *the engine's environment* (for the model, `ANTHROPIC_MODEL`; for the runner and the limit, the variables above) or *the default*. A model or effort that is not chosen is passed as no option, so Claude Code decides. The page also shows whether Claude Code is signed in.
- **Choose:** the runner (`claude -p` or the Agent SDK), the model (`opus`, `sonnet`, `haiku`, `fable`, plus any under `models:` in the settings file), the effort (`low`, `medium`, `high`, `xhigh`, `max`) and the limit on running turns (1 to 10). *Default* removes your choice. A choice applies from the next turn, for all repos; a running turn keeps what it started with, and lowering the limit below what is running stops nothing. Choosing the Agent SDK when it is not installed is refused and says what to install.
- **Coding agents:** Claude Code, Codex CLI and Gemini CLI, whether each is on the engine's `PATH` and its version. Only Claude Code can be picked; the others are marked *not supported yet*.
- **Settings file:** your choices are kept in `~/openspec/openspec-ui.settings.yaml` (change the place with `OPENSPEC_UI_SETTINGS_FILE`), outside git. You may edit it:

  ```yaml
  runner: cli          # cli | sdk
  model: opus
  effort: high
  max_turns: 4         # 1 to 10
  models: [claude-opus-4-1]   # more model names to offer
  ```

  A file that is not valid, or holds a value the page does not offer, is shown on the page and left as it is; no turn starts until you fix it. The page and its routes accept only these values: no program paths, addresses or keys, and nothing that changes permission requests.

Each finished turn records the model the agent reported, and the Chat Log shows it in the turn's header. A turn recorded before this, or for which the agent reported none, shows no model. A conversation can go on after a change of model or runner, because both runners resume Claude Code's own session.

The database holds your messages, the agent's replies and the commands and file contents it asked to use. Keep it private and out of git.

## Database

```bash
alembic upgrade head   # create or update the schema at OPENSPEC_UI_DATABASE_URL
```

All persistence goes through `openspec_ui.db.repository`; models use only portable types (UUID keys, UTC timestamps, JSON columns), so an enterprise database is a URL change.

## OpenSpec Console

One page for a repo that uses OpenSpec: milestone progress, specs, changes and their documents, with a chat with Claude Code in the sidebar. It needs the `openspec` and `claude` CLIs, signed in, and a current `graph-store` (required, see [Quick start](#quick-start)), all on the machine where the engine runs:

```bash
pip install -e ~/openspec/graph-store/graph_store     # required, unless already done; or set OPENSPEC_UI_STORE_COMMAND to the command's path
graph-store register ~/openspec/openspec-ui           # once per repo: a folder, or a git URL to clone
cd ~/openspec/openspec-ui                             # `alembic` needs this folder
alembic upgrade head                                  # once, and after schema updates
openspec-ui serve                                     # in one terminal
openspec-ui ui                                        # in another, then open http://127.0.0.1:8501 (--port to change)
```

Only repos registered with `graph-store` can be picked. One with no code folder recorded (`graph-store locations` shows which) can be browsed, but its chat is off.

- **Repo** picks a registered repo. The button beside the label reloads the list of repos; the one beside the dropdown refreshes the picked repo's roadmap.
- The **View** dropdown offers three views: **Milestones** (with unplanned changes), **Specs** and **Changes**. The last two list each entry with its state and show the picked one's `.md` documents, a change's proposal, design and tasks in tabs. Entries are links and the address records repo, view and entry, so it can be bookmarked (`/?repo=ui&view=changes&item=add-roadmap-page`).
- The roadmap refresh button writes `openspec/roadmap.graph.yaml` in the OpenSpec root that holds the repo's specs; opening the page only reads.
- **Snapshot** (at the bottom of the sidebar) also keeps a dated, named copy in `openspec/roadmaps/`, never overwritten.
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

- The agent works **in your own checkout**, not a copy (a repo cloned from a URL is different, see [Worktrees](#worktrees-for-repos-cloned-from-a-url)), with the repo's OpenSpec store, using your Claude Code settings, skills and `CLAUDE.md`. Type a message or a skill such as `/openspec-explore`. Git is your undo.
- It runs on your Claude Code **subscription sign-in**; API key variables are not passed to it.
- **Buttons** send a workflow step for you: **Explore**, **Design** (`/openspec-propose`), **Apply** and **Archive**, for the change picked in the Changes view. The one that fits its phase is highlighted; none has to come before another. Hover to see what will be sent. **Save exploration** asks the agent to write the conversation's findings into a change's `explore.md`.
- **Apply on several changes:** tick two or more in-progress changes in the Changes list and **Apply** runs them one after another, each in a new conversation. They run in list order, except that a change runs after the ticked changes it must start after. That is read from one line of its `tasks.md`, the first that begins with "Start after", with the names in backticks: "Start after `add-login` and `add-users` are done." A dependency worded differently is not seen. Just before each change starts, the engine checks those names. A prerequisite is done when it is archived or all its tasks are ticked. If one is not done, or is not a known change, the change is **skipped** with the reason shown, and the queue goes on. Changes that wait for each other are all skipped. A failed or stopped turn ends the queue. Apply on a single change does not check this line.
- **Request change** and **Approve** are links above each document of a change. Request change sends your comment, the change and the document to the agent (`/openspec-update-change`); an archived change does not offer it. For approvals see [Decisions](#decisions).
- The line above the chat names the change picked in the **Changes** view and its phase: explore, design, build or archive. Both are sent with each message. In the other views no change is selected. The phase blocks nothing.
- **Permissions:** what your settings already allow runs. Anything else is shown in full with **Allow once**, **Allow session** (that tool with that command or file) or **Deny**, and waits for you. The agent's questions appear the same way.
- **Accept All** (beside Save exploration) answers permission requests with yes, including one already waiting. It is off by default, covers one repo's conversation, and is off again after **New conversation** or an engine restart. Each command it accepts is logged and shown. Questions still wait for you, and deny rules in your settings still apply. **A call that looks destructive still waits for you:** `rm`, `git reset --hard`, `git clean`, a forced push, SQL `DELETE`/`DROP`/`TRUNCATE`, `rmtree` and the like. The check reads the command's text, so **it can miss things**: a script or program the agent runs can delete files without any of those words. The one exception is cleaning up a scratch folder: `rm`/`rmdir` whose every target is inside `/tmp`, `/var/tmp`, `$TMPDIR` or a variable set once from `mktemp` (`d=$(mktemp -d); ...; rm -rf "$d"`) is let through; a `..`, a glob, a bare `/tmp` or anything else in the command still waits. Calls your settings already allow are never asked about, destructive or not.
- **Copy** under each finished turn puts the agent's reply on the clipboard as markdown.
- **Stop** ends the turn (it does not pause it) and denies what was waiting. Files already changed stay changed; send another message to go on. Each repo keeps one conversation, also across engine restarts, until **New conversation**. A restart denies what was waiting.
- **The log** (the database) records messages, actions, your answers, and each turn's time and token counts. It does not hold hidden reasoning or command output. After each turn the page is refreshed, which rewrites `roadmap.graph.yaml`.
- **Chat Log** (the second page, linked at the top of the sidebar) keeps its filters and list in the sidebar. It lists every recorded conversation, open or closed and also of repos that are no longer registered, newest activity first. Filter by repo, change and the date from which there was activity, and search (ignoring case) what you sent, the agent's replies and questions, errors, and the commands and file paths of its actions. Pick one to read it turn by turn: the time, change and phase, how it ended, the duration, the model the agent reported and the reported token counts. Each turn's actions and permission answers are collapsed, with their number and the number denied, refused and accepted automatically visible; open them to see each command in full. The page only reads, so it changes nothing and a running turn goes on. Command output and hidden reasoning are not recorded, so they are not there.
- The Console has no git buttons. The agent can commit or push if you ask, with your own git setup and permissions.
- An agent you allow to run `curl` could call the engine on this machine. Read a command before allowing it.
- If a turn fails naming the model, check `ANTHROPIC_MODEL` in the shell that runs the engine: it overrides your settings.

**Agent SDK** instead of `claude -p` (same behaviour):

```bash
pip install -e '.[sdk]'
OPENSPEC_UI_RUNNER=sdk openspec-ui serve
```

### Worktrees, for repos cloned from a URL

A repo registered from **your own folder** is worked in directly: one folder, one conversation, one turn at a time. Nothing in this section applies to it. A repo registered **by URL** is cloned into `OPENSPEC_UI_WORKTREE_DIR`, and there several changes can be worked on at once. (If its OpenSpec documents are inside the code repo itself, it is treated like an own folder.)

- **One worktree, branch and conversation per change.** At a change's first turn the engine makes `<worktree dir>/.changes/<clone>/<change>` on the branch `openspec/<change>`, from the remote's default branch, or continues that branch if it exists. With no change selected, the agent works in the clone. Stop, Accept All and New conversation are about the conversation shown. If the worktree cannot be made, the turn ends with the reason and no agent starts.
- **What you said while exploring** with no change selected is not in the change's conversation. Use **Save exploration**.
- **Files git does not hold**, such as `.env` or `node_modules/`, are not in a new worktree. The chat names them; nothing is copied. Permission rules in an ignored `.claude/settings.local.json` are among them.
- **Blocked:** a second turn on the same change, a turn on a change that waits in a queue, and a second **Archive** in the same repo, since both write the main specs. "Archive it" typed in your own words is not recognized as an Archive.
- **Warned about, never blocked:** another open change that modifies the same spec, and another worktree that changed the same files. Files are compared when a turn ends, so later edits made outside the Console are not seen until the next turn.
- **Elsewhere in the repo:** the top of the chat links to other changes that are running or wait for your answer.
- **Apply on several changes** runs each in its worktree and leaves the repo's other changes free. A change is skipped while one it must start after has a branch that is not merged, because its code would be missing. A worktree made before that merge does not get the merged code by itself; ask the agent to update the branch.
- **Committing, pushing and pull requests** are yours to do, or to ask the agent for. The Console has no buttons for them.
- **Remove worktree** is offered on an archived change that still has one. It needs a merged pull request on GitHub whose last commit is the one the branch holds (so squash merges work), and nothing uncommitted. It lists the ignored files that will be deleted and asks first. It uses the GitHub CLI, `gh`, signed in. Without it, or on another host, the page shows the git commands to do it yourself.
- **Not covered:** two engines on the same clones, work done in a terminal, and an agent that leaves its worktree. All agents run under one account with its git credentials, so this alone does not make the engine safe to share with a team.

After updating to this version, run `alembic upgrade head`.

### Decisions

Decisions are kept in `openspec/decisions.yaml` of the repo's OpenSpec root, for you to commit. The file is the record, not the database; no file means no decisions. The **Decisions** view lists them, pending ones first, and the view picker shows how many are pending.

- **The agent's questions** are added as pending, and the agent waits. Answer in the chat or in the Decisions view. If the turn no longer waits, because you stopped it or the engine restarted, the question stays pending and your answer is sent as the next message of the repo's conversation. Permission requests are only logged; they are not decisions.
- **Approve** records that you approved one document (proposal, design, tasks or a spec delta) as it is now. It is optional, nothing waits for it, and there is no approval of a whole change. If the document is edited later, the page says it changed since approval. If it changed after the page showed it, Approve is refused, so read it again first.
- **By hand:** a file with one list named `decisions`. A pending entry needs an `id`, a `status` and a `question`:

  ```yaml
  decisions:
  - id: ship-friday
    status: pending          # pending | answered | approved
    change: add-login        # optional
    question: Ship on Friday?
    options: [Ship, Wait]    # optional
  ```

  Answering such an entry records the answer and starts no agent. The Console adds entries and fills pending ones, and never changes a resolved one. It rewrites the file when it does, so YAML comments are lost. A file it cannot read is reported and left as it is.
- The agent is told not to edit entries. That is an instruction, not a lock.
- Engines that write the file at the same moment take turns, using a lock file in the checkout's `.git` folder. It is held only while writing, for at most 10 seconds of waiting. Edits by hand or by an agent do not take it.

## Demo without the agent

`openspec-ui serve --demo` starts the engine with a scripted chat that answers every message with a fixed reply and makes no API calls, so the pages can be looked at without signing in to Claude Code.
