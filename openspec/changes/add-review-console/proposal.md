# Proposal

## Why

The checkpoint engine works from a CLI, but its value is human review at gates: reading artifacts, seeing test evidence, and deciding. A terminal is a poor place for that. A Streamlit console makes the critical decision points visible and easy to act on, and gives us something to demo to colleagues. It must stay a thin client so a later React frontend can replace it.

## What Changes

- Add a review API on the engine for what a reviewer needs to see at a gate: change artifacts, the code diff of a run, test evidence, and the decision history.
- Add a Streamlit review console that talks to the engine only over HTTP: pick or start a run, see its state, review the artifacts for the pending gate, decide (approve / request changes), answer agent questions, view test evidence and diff, and follow the trace live.
- Add `openspec-ui ui` to start the console, and document the demo flow.

**Out of scope** (explicitly):
- Any business logic in Streamlit; no direct database or git access from the UI.
- PM-specific views, exports, or sharing; authentication; multi-user.
- Streaming chat input; the console is a decision UI, not a chat.
- CI status; local test output only.
- Changes to gate rules, decision file format, or the database schema.

**Checkpoints touched:** all five gates (rendered and decided in the UI); no change to gate behavior.

## Capabilities

### New Capabilities
- `review-api`: read-only endpoints exposing a run's change artifacts, code diff, test evidence and decision history for review.
- `review-console`: the Streamlit client that lets a human follow a run and make gate decisions and answers through the engine API.

### Modified Capabilities
<!-- None: existing requirements are unchanged. -->

## Impact

- New `src/openspec_ui/ui/` package (Streamlit app and API client), new routes in `api.py`, a diff helper in the worktree module.
- New optional dependency group `ui` (streamlit, httpx).
- Tests use FastAPI's test client and Streamlit's `AppTest`; no browser needed.
