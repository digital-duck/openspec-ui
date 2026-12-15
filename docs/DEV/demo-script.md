# Demo script: checkpoint engine (Slice 1, no UI)

Shows the core claim: an agent works on an OpenSpec change, but cannot pass a gate until a human decides, and every decision is a committed, reviewable file.

Verified on 2026-12-15 with Claude Code 2.1.347 and OpenSpec 2.3.0. Commands below were run as written (steps 1-5 against a scratch repo).

## Prerequisites

- `claude` and `openspec` CLIs installed and logged in; `git` configured with a user name and email.
- A target git repo that already has an `openspec/` directory (any repo after `openspec init`, with a `schema:` in `openspec/config.yaml`).
- This repo installed: see README quick start.

## Setup (once per terminal)

```bash
cd openspec-ui && source .venv/bin/activate
export OPENSPEC_UI_TARGET_REPO=/abs/path/to/target-repo
export OPENSPEC_UI_DATABASE_URL=sqlite:////abs/path/to/openspec-ui.db   # absolute path
export OPENSPEC_UI_TEST_COMMAND="pytest"                                # or "npm test"
alembic upgrade head
```

The agent works in a separate git worktree under `~/.local/share/openspec-ui/worktrees` (override with `OPENSPEC_UI_WORKTREE_DIR`). Your checkout is never modified.

## Walkthrough

1. **Start a run**
   ```bash
   openspec-ui new add-shout-flag --intent "Add a --shout flag to app.py that upper-cases the greeting"
   ```
   Note the `id`; call it `$RID`.

2. **Let the agent draft the proposal.** It stops at the first gate.
   ```bash
   openspec-ui advance $RID        # -> state: waiting_gate, pending_gate: proposal
   ```
   If the agent asks a question instead, `state` is `waiting_answer`; reply with
   `openspec-ui answer $RID "your answer"` and run `advance` again.

3. **Review the artifact** in the worktree (`worktree_path` from `openspec-ui status $RID`):
   `openspec/changes/add-shout-flag/proposal.md`.

4. **Decide.** Either send it back or approve:
   ```bash
   openspec-ui decide $RID proposal request_changes --comment "State what is out of scope" --user you
   openspec-ui advance $RID        # agent revises; gate reopens
   openspec-ui decide $RID proposal approve --comment "Scope is right" --user you
   ```
   Try `openspec-ui advance $RID` before deciding: it is refused. That is the point.

5. **Inspect the audit trail**
   ```bash
   git -C <worktree_path> log --oneline          # stage output and each decision, as commits
   ls <worktree_path>/openspec/changes/add-shout-flag/decisions
   openspec-ui trace $RID                         # ordered agent messages/actions with commit SHAs
   ```
   Each decision file records who, when, which gate, and the comment. The trace states its own scope: agent messages and actions, not internal reasoning.

6. **Continue.** Repeat `advance` / `decide` for gates `design`, `tasks`, `before_apply`, `after_tests`. At `after_tests` the decision file records the local test exit code and stores the test output next to it.

7. **Optional: HTTP API.** `openspec-ui serve` (127.0.0.1:8000 only; docs at `/docs`) exposes the same operations, plus an SSE stream at `/runs/{id}/events/stream`.

## Automated checks

```bash
pytest                                                    # 80+ tests, no network
OPENSPEC_UI_INTEGRATION=1 pytest -m integration -s        # real Claude: question -> answer -> request changes -> approve
```

## Result notes (first real runs)

- Question protocol works: with structured output the agent paused with `needs_answer`, the engine resumed the same session with the human's answer.
- Real proposal drafted and revised after reviewer feedback; three decision files (answer, request_changes, approve) committed in order; trace had 18 events linked to commit SHAs. Three real turns took about 20 seconds.
- Observed cost is a few cents per turn.

## Known limits (be upfront about these in the pitch)

- Single-user, local, no auth. Enterprise controls (auth, RBAC, retention of stored code/traces) are not built.
- Full event traces live only in the database in v1; decisions are rebuildable from git, traces are not.
- The database and worktrees contain proprietary code and agent output. Keep the DB file out of git and check workplace policy before using a real repo.
- No UI yet (Streamlit viewer and decision cards are the next change). No CI integration; local test output only.
- Only the first gate was exercised against the real agent end to end; later stages are covered with a scripted agent. Run the full flow on a toy repo before demoing it live.
- The agent can still choose to guess instead of asking. The gates are enforced by the engine, so a guess still has to pass human review.

## Demo with the review console

Two terminals, same environment variables as above (`alembic upgrade head` once).

```bash
openspec-ui serve --demo       # terminal 1: engine with a scripted agent (use plain `serve` for Claude Code)
openspec-ui ui                 # terminal 2: console at http://127.0.0.1:8501
```

1. Type your name under "Reviewer name" (recorded in each decision file).
2. Sidebar: change name `add-shout-flag`, describe the intent, "Start run".
3. "Continue run". The demo agent asks which tests to commit to: answer, then "Continue run" again.
4. At the proposal gate read the artifact. Press "Request changes" with an empty comment (refused: a comment is required), then with a comment, then "Continue run" and approve.
5. Repeat at design, tasks, and before apply. At "after tests" the console shows the test result in words, the output, and the code diff.
6. After the last approval, "Finish run". Open the "Decisions" and "Trace" views, then look at `openspec/changes/add-shout-flag/decisions/` in the worktree: each click is a committed file.

Verified 2026-12-15 by driving the real console over Streamlit's agent API against a live engine (all five gates, one question, one revision): seven decisions recorded and committed, test evidence stored beside the final one.
