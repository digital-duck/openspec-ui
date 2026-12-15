# Design

## Context

The engine (archived change `add-checkpoint-engine`) already exposes runs, gates, decisions, answers, events (polling and SSE) and cancel over HTTP on loopback. The Streamlit console is a v1 demo client, expected to be replaced later by a production frontend, so everything it needs must come from the API. See proposal.md for scope.

Constraints: Streamlit 1.68 is installed; follow native components, no custom CSS, sentence-case labels, Material icons, labelled inputs, and state shown in text, not color alone.

## Goals / Non-Goals

**Goals:**
- Make each gate reviewable in one screen: what the agent produced, evidence, and the decision controls.
- Keep the UI replaceable: no rules, git, DB or filesystem access in the UI package.
- Testable without a browser (`AppTest` plus FastAPI's test client).

**Non-Goals:**
- Visual polish beyond native layout; theming; PM views; auth; chat input.
- Pushing events to the browser over SSE (polling via a timed fragment is enough for the demo).

## Decisions

### D1. Review data comes from new read-only API routes
New routes: `GET /runs/{id}/artifacts`, `/diff`, `/evidence` (decisions already exist). The server reads the worktree and git, so the client never does. Alternative: let Streamlit read the worktree directly. Rejected: it ties the UI to the engine's machine and breaks the React-swap goal.

Artifacts are read only from inside the change directory (`openspec/changes/<name>/`); the path is resolved and checked to stay inside it. The diff is `git diff <merge-base>..HEAD` where the base is the merge-base of the run branch and the target repo's current HEAD, plus `--numstat` for the file summary. Known limit: if the run branch is later merged into the target branch, the base moves and the diff empties. The base commit is not stored today because the schema is out of scope here; recording it on the run is a follow-up.

### D2. Thin API client, injected for tests
`ui/client.py` wraps `httpx` with one method per route and raises a single `ApiError` (message from the engine's `detail`, or "engine unreachable at <url>"). The app builds its client from `OPENSPEC_UI_API_URL` (default `http://127.0.0.1:8000`). Tests substitute a client backed by FastAPI's `TestClient`, which is an httpx client, so no network or server is needed.

### D3. Page structure
One page. Sidebar: run selector and a "New run" form (global controls only). Main area: header with change name and a text state badge; then, by state:

```
  state            main area
  ---------------  ------------------------------------------------
  waiting_gate     gate card: artifact tabs + decision form;
                   after_tests also shows evidence + diff
  waiting_answer   question card: options (segmented control /
                   radio) or text area, submit
  idle / failed    "Continue" button (+ last error if failed)
  running          status text, cancel button, auto-refresh
  done / cancelled summary
  always (tabs)    Trace | Decisions | Artifacts | Diff
```

Decisions use one `st.form` with a comment box and two submit buttons (Approve, Request changes); an empty comment on request-changes is refused client-side and the engine remains the authority (a 409 is shown verbatim).

### D4. Live refresh with a timed fragment
The trace and state area is an `@st.fragment(run_every=...)`, with the interval set only while the run is `running` and no timer otherwise, so idle runs cause no traffic. No `while`/`sleep` loops.

### D5. Which artifacts belong to which gate
Display mapping lives in the UI (presentation only): proposal gate shows proposal; design gate shows specs and design; tasks gate shows tasks; before-apply shows the tasks and a reminder of what apply will do; after-tests shows evidence and diff. The set of gates and their order stay the engine's concern; the UI simply renders `pending_gate` it is given.

### D6. Accessibility and style
Native elements only, `st.set_page_config(page_title=...)`, labelled inputs, failures stated in words ("Tests failed (exit code 1)"), `alt=` on dataframes, errors via `st.error` not toasts.

## Risks / Trade-offs

- [Diff base moves after the branch is merged] → Documented limit; follow-up to store the base commit.
- [Large artifacts or diffs slow the page] → Server truncates artifact text and diff at a size cap and says so; UI shows the notice.
- [Polling load] → Timer only while running, ~2s interval.
- [Streamlit reruns reset form state] → Keyed widgets and `st.form` so comments survive refreshes of the fragment.
- [Local single-user only] → The API binds to loopback; the console inherits that.

## Open Questions

- Whether to bundle a seeded demo mode (fake agent) for rehearsing without API cost. Does not change specs or tasks.
