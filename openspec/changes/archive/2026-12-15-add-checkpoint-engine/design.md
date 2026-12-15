# Design

## Context

New repo, nothing built yet. See proposal.md for motivation and scope. Constraints that shape the approach:

- `openspec` has no runtime: it is files plus a CLI (`openspec status --json`, `instructions --json`). Run state must be derived from those, not duplicated.
- Claude Code (checked against the locally installed CLI) offers `-p`, `--output-format stream-json`, `--json-schema`, `--resume <id>`, `--session-id`, `--permission-mode` and `--permission-prompts`. Exact flag behavior must be re-verified when the version changes.
- The repo must clone and run standalone at work: local config only, no external store, no network services besides the Claude CLI.
- v1 is single-user and local. The engine API is the long-lived asset; the Streamlit client built later is disposable.

## Goals / Non-Goals

**Goals:**
- Prove the pause / decide / resume round-trip with a real Claude Code run and a real committed audit record.
- Keep the engine free of UI assumptions so a React frontend can replace Streamlit.
- Keep gate logic and audit logic testable with a fake runner and no network.

**Non-Goals:**
- Concurrency across many runs or users. One active run at a time is acceptable.
- Auth, RBAC, retention policy, encryption of stored traces (v2).
- Resilience to every Claude CLI output change; we pin and test against one version.

## Decisions

### D1. Git is canonical; the database is a rebuildable index
Decisions are written as files in the change directory, committed on the run's branch. The database stores runs, events, decisions and feedback, and a `reindex` command rebuilds decision history from files. Alternative: DB as primary with periodic export. Rejected because an approval that exists only in a DB can be altered or lost without trace, which defeats the audit claim.

Where state lives:

```
  openspec/changes/<name>/   proposal, design, specs, tasks   (git)
  openspec/changes/<name>/decisions/NNN-<gate>.md             (git, canonical)
  database                   runs, events, decision index,    (rebuildable,
                             test evidence, UI state, notes    except events)
```

Events (full traces) exist only in the database in v1. The decision files record a trace reference and the commit SHA; trace loss does not erase approvals but does lose detail. Accepted for v1.

### D2. Gate protocol: structured turn results
Each agent turn runs `claude -p` with `--json-schema` requiring a result of the form `{status: "done" | "needs_answer", question?, options?[]}`. Prompts (appended system prompt) instruct the agent to return `needs_answer` instead of guessing. The engine parks the run, stores the session ID, and resumes with `--resume <id>` plus the answer. Alternative: parse free text for questions. Rejected as brittle. Alternative: Claude's own interactive question tool. Rejected because it needs an interactive session. Residual risk: the agent may still guess; mitigated by the mandatory gates, which are enforced by the engine and do not rely on agent cooperation.

Mandatory gates are an engine property, not an agent behavior: the engine only runs the next stage after a decision exists.

### D3. Run state is a small explicit machine over derived facts
States: `idle`, `running`, `waiting_gate(gate)`, `waiting_answer`, `failed`, `cancelled`, `done`. The current stage is derived from `openspec status --json` plus the recorded decisions; the state machine only stores the transient bits (running process, pending question). On restart, the engine reads recorded state and OpenSpec status to reconstruct the pending gate.

### D4. Worktree per run
Each run uses `git worktree add` on a new branch (e.g. `ui/<change>-<short-id>`). The user's checkout is never touched. Alternative: Claude's `--worktree` flag. Rejected for v1 because the engine needs to own branch naming, commits of decision files, and cleanup.

### D5. Runner interface
`AgentRunner.run_turn(workdir, prompt, session_id?, schema) -> AsyncIterator[Event]` with `ClaudeCodeRunner` and `FakeRunner`. All engine tests that do not target the real CLI use `FakeRunner`; a single marked integration test uses the real CLI.

### D6. Permissions for the agent
Claude runs with a restricted tool allowlist and an explicit permission mode inside the worktree, with no bypass-all flag. File edits are limited to the worktree. Which commands are allowed (e.g. the target repo's test command) is configured per target repo. Details are defined in tasks.

### D7. Database layer
SQLModel (SQLAlchemy) behind a repository interface, Alembic migrations from the first table, SQLite via URL from config. UUID primary keys, UTC timestamps, JSON columns for event payloads. Every table with user data carries `user_id` and `workspace_id` (fixed to a local default in v1). No raw SQL, no SQLite-specific features (including `AUTOINCREMENT` and `PRAGMA` dependence). Repository tests run against SQLite now and are written so a Postgres URL can be added in CI later.

### D8. API surface (engine-only)
FastAPI routes: create run, get run, list events (polling and SSE), list pending gate, post decision, cancel, reindex. A small CLI (`openspec-ui ...`) calls the same service layer so the round-trip can be demonstrated without a UI. Streamlit later consumes only these routes.

### D9. Test execution
After apply, the engine runs the target repo's configured test command (pytest or npm) in the worktree and stores exit code and output as evidence. CI is out of scope.

## Risks / Trade-offs

- [Agent ignores the "ask, don't guess" instruction] → Engine-enforced gates; the audit trail shows the agent's actions even when it did guess; later iterate on prompts.
- [Claude CLI flags or stream format change] → Pin and record the tested version; isolate parsing in one module with fixtures from real output.
- [Traces and diffs contain proprietary code stored in a local DB] → Keep the DB file out of git by default; document that retention and access control are v2; confirm workplace policy before running on a real repo.
- [Events live only in the DB] → Accepted for v1; note in docs. Revisit by writing trace summaries to git if reviewers need them.
- [A single active run] → Acceptable for a single-user demo; the schema does not prevent more later.
- [Running an agent with shell access from a web service] → Single-user local binding (127.0.0.1 only), worktree isolation, restricted tools, no bypass-permissions mode.

## Open Questions

- Package layout and tooling (uv vs pip, project name for the Python package). Does not affect specs or tasks beyond naming.
- Exact decision-file format (front matter plus body is the leaning). Fixed during implementation; the spec only requires the listed fields.
