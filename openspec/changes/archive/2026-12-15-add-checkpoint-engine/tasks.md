# Tasks

## 1. Project scaffold

- [x] 1.1 Create the Python package, `pyproject.toml`, and a local config module (database URL, target repo path, test command, bind address 127.0.0.1); verify `pip install -e .` and `pytest` (zero tests) both succeed in a fresh venv
- [x] 1.2 Add a README quick start for clone, install and run; verify the documented commands run as written on a clean checkout

## 2. Database layer

- [x] 2.1 Define models (Run, Decision, Event, TestEvidence) with UUID keys, UTC timestamps, JSON payload columns, `user_id` and `workspace_id`; verify with unit tests on model construction
- [x] 2.2 Add the repository interface and SQLite implementation, plus Alembic migrations; verify `alembic upgrade head` creates the schema and repository tests pass
- [x] 2.3 Verify no SQLite-specific SQL is used (grep check in a test) and that the database URL comes only from config

## 3. Runner interface and worktrees

- [x] 3.1 Implement worktree create/cleanup for a run on a new branch; verify with a test on a temp git repo that the original checkout is untouched
- [x] 3.2 Define `AgentRunner`, typed events, and `FakeRunner` driven by a script; verify events stream in order in a unit test
- [x] 3.3 Implement `ClaudeCodeRunner` (stream-json parsing with the turn-result schema, `--resume`, restricted tools, cancel); verify parsing against recorded real-output fixtures, including a malformed-output case

## 4. OpenSpec integration

- [x] 4.1 Wrap `openspec status --json` and `new change` calls and derive the next ready artifact; verify with tests against a fixture OpenSpec repo
- [x] 4.2 Implement the local test-command runner capturing exit code and output; verify with passing and failing sample commands

## 5. Gates and run state machine

- [x] 5.1 Implement the run state machine and the five mandatory gates, enforced by the engine; verify a test that cannot start apply without the before-apply approval
- [x] 5.2 Implement decision types (approve, request-changes with required comment, answer) including re-running a stage after request-changes; verify with FakeRunner tests for each scenario in checkpoint-gates
- [x] 5.3 Implement agent-raised questions (`needs_answer`, park, resume with stored session); verify with a FakeRunner test that the answer reaches the resumed turn
- [x] 5.4 Reconstruct pending gate from recorded state after restart; verify with a test that rebuilds the engine mid-wait

## 6. Audit trail

- [x] 6.1 Write decision files into the change directory and commit them on the run branch, append-only; verify file content, commit, and that repeated decisions add files
- [x] 6.2 Persist ordered events with stage and commit SHA, with honest labelling (messages and actions only); verify ordering and labelling in tests
- [x] 6.3 Link test evidence to the after-tests decision; verify the decision file references exit code and stored output
- [x] 6.4 Implement `reindex` from committed decision files and a discrepancy report; verify rebuilding an empty database and a conflict case

## 7. API and CLI

- [x] 7.1 Implement FastAPI routes (create run, get run, events with polling and SSE, pending gate, post decision, cancel, reindex); verify with API tests using FastAPI's test client and FakeRunner
- [x] 7.2 Implement the `openspec-ui` CLI over the same service layer; verify a scripted session drives a FakeRunner run from start to done

## 8. End-to-end proof

- [x] 8.1 Add one marked integration test that drives a real Claude Code run on a small fixture repo through proposal gate, a question, approve, request-changes, and approve again; verify the committed decision files and trace match what happened
- [x] 8.2 Record a short demo script and result notes in `docs/DEV/`; verify a teammate can follow it from a fresh clone

## Workflow follow-up

- Review the change with the user before applying.
- Archive the change after the integration proof passes and the user confirms.
