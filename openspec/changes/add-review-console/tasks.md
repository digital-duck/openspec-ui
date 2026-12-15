# Tasks

## 1. Review API

- [x] 1.1 Add `GET /runs/{id}/artifacts` (proposal, specs, design, tasks; text capped, path confined to the change directory); verify with API tests for partial artifacts, multiple specs, a traversal attempt, and a 404 for unknown runs
- [x] 1.2 Add a worktree diff helper and `GET /runs/{id}/diff` (merge-base diff, per-file added/removed counts, size cap); verify with tests on a temp repo for changes, no changes, and truncation
- [x] 1.3 Add `GET /runs/{id}/evidence` (command, exit code, passed flag, time, output); verify with passing and failing evidence tests
- [x] 1.4 Verify review routes are read-only and decisions return oldest first; test that repeated reads leave run state, decisions and branch HEAD unchanged

## 2. Client and entry point

- [x] 2.1 Add `ui/client.py` (httpx wrapper, one method per route, `ApiError` with the engine's message or an unreachable-engine message); verify with tests using `TestClient`, a 409 mapping, and an unreachable URL
- [x] 2.2 Add `openspec-ui ui` (starts `streamlit run` on the console with the API URL from config) and an `OPENSPEC_UI_API_URL` setting; verify the command builds the expected `streamlit run` invocation in a unit test

## 3. Console

- [x] 3.1 Build the page skeleton: page title, sidebar run list, new-run form, run header with a text state badge, empty and unreachable-engine states; verify with `AppTest` (empty state, select a run, engine down shows an error)
- [x] 3.2 Add the gate card: artifact tabs per gate, decision form with approve / request changes and comment rule, engine errors shown verbatim; verify with `AppTest` for approve, empty-comment refusal, and a 409
- [x] 3.3 Add the after-tests card: test result in words, output, diff and file summary; verify with `AppTest` for passing and failing evidence
- [x] 3.4 Add the question card (options or free text) and the continue / cancel controls; verify with `AppTest` that answers and continue call the engine
- [x] 3.5 Add the trace and decisions tabs with the scope statement and the timed refresh fragment (interval only while running); verify with `AppTest` that the scope text appears and the timer is off when not running

## 4. Demo

- [x] 4.1 Run the console against a live engine using the Streamlit agent API and a scripted agent, walking a run through all five gates; verify state, gate cards and decision files at each step and fix any warnings in the server log
- [x] 4.2 Update README and `docs/DEV/demo-script.md` with the console flow; verify the documented commands run as written

## Workflow follow-up

- Review the change with the user before archiving.
- Archive after the live walkthrough passes.
