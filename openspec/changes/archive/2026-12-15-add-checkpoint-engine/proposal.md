# Proposal

## Why

Agent-assisted coding is fast but unauditable: decisions are made inside a chat nobody reviews. OpenSpec gives us reviewable artifacts (proposal, design, specs, tasks), but nothing forces a human decision at those points or records it. The riskiest assumption behind openspec-ui is that an agent can reliably pause for a human, resume after the decision, and leave a trustworthy record. This change proves that with an engine-only slice, before any UI is built, so the pilot pitch rests on something demonstrated.

## What Changes

- Add a FastAPI engine that drives one OpenSpec change through its lifecycle by running OpenSpec CLI commands and Claude Code (`claude -p --output-format stream-json`) behind a single runner interface.
- Add a checkpoint model: the engine pauses at each mandatory gate (approve proposal, design, tasks, before apply, after tests) and blocks until a human decision is recorded. Agent-raised mid-run questions use the same pause/resume mechanism.
- Add an audit trail: every decision and its comment is written to a committed file in the change directory (git is canonical) and indexed in the database.
- Add a run trace: agent messages, tool calls, file edits and local test output are captured and stored with the commit SHA they relate to.
- Add a database layer: repository interface with a SQLite v1 backend, Alembic migrations, UUID keys, UTC timestamps, `user_id` and `workspace_id` on records.
- Work happens in an isolated `git worktree` per run.
- Add a minimal CLI/HTTP way to submit decisions so the round-trip can be demonstrated without a UI.

**Out of scope** (explicitly):
- Any Streamlit or other UI (next change: read-only viewer, then decision cards).
- Test result collection beyond local `pytest`/`npm` output; CI integration.
- PM-facing exports, authentication, RBAC, multi-user, enterprise database.
- Support for agents other than Claude Code.
- Reverse-engineering specs from an existing repo (stress test, after the first demo).
- Capturing hidden model reasoning. We record what the agent said and did only.

**Checkpoints touched:** all five mandatory gates, plus the agent-raised question pause.

## Capabilities

### New Capabilities
- `checkpoint-gates`: pausing a run at mandatory and agent-raised gates, accepting approve / request-changes / answer decisions, and resuming or re-running accordingly.
- `agent-runner`: running Claude Code and OpenSpec headlessly in an isolated worktree behind one runner interface, streaming structured events.
- `audit-trail`: recording decisions and run traces, with git-committed decision files as the source of truth and the database as an index.

### Modified Capabilities
<!-- None: no existing specs. -->

## Impact

- New Python backend (FastAPI, SQLModel/SQLAlchemy, Alembic) in this repo, runnable standalone after clone.
- Depends on locally installed `openspec` and `claude` CLIs and on `git`.
- The database stores code diffs and traces locally. Retention and access control are a v2 concern and are noted in the design.
- Creates `decisions` files inside change directories of the target repo, which are committed there.
