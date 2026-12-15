"""Rendering for the review console. No rules live here: the engine decides what is allowed.

Everything is fetched through ApiClient. The only knowledge the UI carries is how to
*present* things (which artifacts to show beside which gate, how to word a state).
"""

from __future__ import annotations

import os
from typing import Any, Optional

import streamlit as st

from .client import ApiClient, ApiError

# Presentation only: which artifacts a reviewer wants beside each gate (D5).
GATE_ARTIFACTS: dict[str, tuple[str, ...]] = {
    "proposal": ("proposal",),
    "design": ("specs", "design"),
    "tasks": ("tasks",),
    "before_apply": ("tasks",),
}
GATE_TITLES = {
    "proposal": "Approve the proposal",
    "design": "Approve the specs and design",
    "tasks": "Approve the task list",
    "before_apply": "Approve before the agent changes code",
    "after_tests": "Approve the result after tests",
}
STATE_TEXT = {
    "idle": ("Ready to continue", ":material/play_circle:"),
    "running": ("Agent is working", ":material/autorenew:"),
    "waiting_gate": ("Waiting for your decision", ":material/gavel:"),
    "waiting_answer": ("Agent is asking a question", ":material/help:"),
    "failed": ("Failed", ":material/error:"),
    "cancelled": ("Cancelled", ":material/cancel:"),
    "done": ("Done", ":material/check_circle:"),
    "imported": ("Imported from files", ":material/inventory_2:"),
}
VIEWS = ["Trace", "Decisions", "Artifacts", "Diff"]
REFRESH_SECONDS = 2


def get_client() -> ApiClient:
    """The console's client. Tests seed `st.session_state['_client']`."""
    if "_client" not in st.session_state:
        st.session_state["_client"] = ApiClient(os.environ.get("OPENSPEC_UI_API_URL", "http://127.0.0.1:8000"))
    return st.session_state["_client"]


def flash(kind: str, message: str) -> None:
    """Remember a message across the rerun that follows an action."""
    st.session_state["_flash"] = (kind, message)


def show_flash() -> None:
    kind, message = st.session_state.pop("_flash", (None, None))
    if kind == "success":
        st.success(message)
    elif kind == "error":
        st.error(message)


def state_label(run: dict[str, Any]) -> str:
    text, _ = STATE_TEXT.get(run["state"], (run["state"], ":material/info:"))
    if run["state"] == "waiting_gate" and run.get("pending_gate"):
        return f"{text}: {run['pending_gate'].replace('_', ' ')}"
    return text


def run_option_label(run: dict[str, Any]) -> str:
    return f"{run['change_name']} ({run['state'].replace('_', ' ')})"


def summarize_event(e: dict[str, Any]) -> str:
    """One line describing a trace event (agent messages and actions only)."""
    d = e.get("data") or {}
    kind = e["kind"]
    if kind == "message":
        return d.get("text", "")
    if kind == "file_edit":
        return f"{d.get('tool', 'edit')} {d.get('path', '')}"
    if kind == "tool_call":
        inp = d.get("input") or {}
        detail = inp.get("command") or inp.get("file_path") or inp.get("pattern") or ""
        return f"{d.get('tool', 'tool')} {detail}".strip()
    if kind == "question":
        return d.get("question", "")
    if kind == "commit":
        return f"{d.get('sha', '')[:8]} {d.get('message', '')}"
    if kind == "test_output":
        return f"{d.get('command', '')} exited with code {d.get('exit_code')}"
    if kind == "finished":
        return f"turn finished: {d.get('status', '')}"
    if kind == "error":
        return d.get("reason", "error")
    return ""


def test_result_text(ev: dict[str, Any]) -> str:
    return "Tests passed (exit code 0)" if ev["passed"] else f"Tests failed (exit code {ev['exit_code']})"


# ---- actions ---------------------------------------------------------------

def _act(label: str, fn, *args, **kw) -> bool:
    """Run an engine call; show the engine's own message on failure. True if it worked."""
    try:
        fn(*args, **kw)
    except ApiError as e:
        st.error(e.message, title=f"{label} was not accepted")
        return False
    return True


def _reviewer() -> Optional[str]:
    return (st.session_state.get("reviewer") or "").strip() or None


# ---- cards -----------------------------------------------------------------

def artifact_tabs(client: ApiClient, run_id: str, wanted: tuple[str, ...]) -> None:
    entries = [a for a in client.artifacts(run_id) if a["id"] in wanted]
    labels = [(a["capability"] and f"spec: {a['capability']}") or a["id"] for a in entries]
    for tab, a in zip(st.tabs(labels), entries):
        with tab:
            if not a["exists"]:
                st.info(f"{a['id']} has not been written yet.")
                continue
            st.markdown(a["text"])
            if a["truncated"]:
                st.caption("Showing the first part of this file only.")


def evidence_and_diff(client: ApiClient, run_id: str) -> None:
    evidence = client.evidence(run_id)
    if not evidence:
        st.warning("No test results were recorded for this run.")
    else:
        ev = evidence[-1]
        (st.success if ev["passed"] else st.error)(test_result_text(ev), title="Test result")
        st.caption(f"Command: {ev['command']}")
        with st.expander("Test output", expanded=not ev["passed"]):
            st.code(ev["output"][-20000:] or "(no output)", language=None)
    diff = client.diff(run_id)
    if diff["files"]:
        st.dataframe(diff["files"], hide_index=True, alt="Files changed on the run branch with lines added and removed")
        with st.expander("Code diff"):
            st.code(diff["diff"], language="diff")
            if diff["truncated"]:
                st.caption("Diff truncated.")
    else:
        st.caption("No code changes on this run yet.")


def gate_card(client: ApiClient, run: dict[str, Any]) -> None:
    gate, run_id = run["pending_gate"], run["id"]
    with st.container(border=True):
        st.subheader(GATE_TITLES.get(gate, f"Decide: {gate}"))
        if gate == "after_tests":
            evidence_and_diff(client, run_id)
        else:
            if gate == "before_apply":
                st.info("Approving lets the agent start changing code in the isolated worktree.")
            artifact_tabs(client, run_id, GATE_ARTIFACTS.get(gate, ()))
        with st.form(f"decision_{run_id}_{gate}"):
            comment = st.text_area("Comment", key=f"comment_{run_id}_{gate}",
                                   help="Required when requesting changes. Saved with the decision.")
            with st.container(horizontal=True):
                approve = st.form_submit_button("Approve", type="primary", icon=":material/check:",
                                                key=f"approve_{run_id}_{gate}")
                changes = st.form_submit_button("Request changes", icon=":material/edit_note:",
                                                key=f"changes_{run_id}_{gate}")
        if approve and _act("Approval", client.decide, run_id, gate, "approve", comment.strip() or None, _reviewer()):
            flash("success", f"Approved {gate.replace('_', ' ')}. Decision recorded.")
            st.rerun()
        if changes:
            if not comment.strip():
                st.error("Add a comment explaining what should change.", title="Comment required")
            elif _act("Request", client.decide, run_id, gate, "request_changes", comment.strip(), _reviewer()):
                flash("success", f"Changes requested at {gate.replace('_', ' ')}. Decision recorded.")
                st.rerun()


def question_card(client: ApiClient, run: dict[str, Any]) -> None:
    q, run_id = run["pending_question"] or {}, run["id"]
    with st.container(border=True):
        st.subheader("The agent needs your input")
        st.markdown(q.get("question", ""))
        with st.form(f"answer_{run_id}"):
            options = q.get("options") or []
            if options:
                answer = st.radio("Choose an answer", options, key=f"answer_choice_{run_id}")
            else:
                answer = st.text_area("Your answer", key=f"answer_text_{run_id}")
            sent = st.form_submit_button("Send answer", type="primary", icon=":material/send:", key=f"send_answer_{run_id}")
        if sent:
            if not (answer or "").strip():
                st.error("Write an answer first.", title="Answer required")
            elif _act("Answer", client.answer, run_id, answer.strip(), _reviewer()):
                flash("success", "Answer sent. Continue the run to let the agent resume.")
                st.rerun()


def idle_card(client: ApiClient, run: dict[str, Any]) -> None:
    with st.container(border=True):
        if run["state"] == "failed":
            errors = [e for e in client.trace(run["id"])["events"] if e["kind"] == "error"]
            st.error(summarize_event(errors[-1]) if errors else "The last step failed.", title="The run failed")
        decisions = client.decisions(run["id"]) if run["state"] == "idle" else []
        finished = bool(decisions) and decisions[-1]["gate"] == "after_tests" and decisions[-1]["type"] == "approve"
        if run["state"] == "failed":
            st.write("You can retry the step.")
        elif finished:
            st.write("Every checkpoint is approved. Finish the run to close it.")
        else:
            st.write("The agent will work until the next checkpoint.")
        label = "Retry" if run["state"] == "failed" else ("Finish run" if finished else "Continue run")
        if st.button(label, type="primary",
                     icon=":material/play_arrow:", key=f"continue_{run['id']}"):
            if _act("Continue", client.advance, run["id"]):
                st.rerun()


def running_card(client: ApiClient, run: dict[str, Any]) -> None:
    with st.container(border=True):
        st.write("The agent is working. This page refreshes automatically.")
        if st.button("Cancel run", icon=":material/stop_circle:", key=f"cancel_{run['id']}"):
            if _act("Cancel", client.cancel, run["id"]):
                st.rerun()


# ---- tabs ------------------------------------------------------------------

def trace_view(client: ApiClient, run_id: str) -> None:
    trace = client.trace(run_id)
    st.caption(f"Scope: {trace['scope']}.")
    rows = [{"#": e["seq"], "Stage": e["stage"] or "", "Kind": e["kind"], "What": summarize_event(e),
             "Commit": (e["commit_sha"] or "")[:8]} for e in trace["events"]]
    if rows:
        st.dataframe(rows, hide_index=True, alt="Ordered agent messages and actions for this run")
    else:
        st.caption("No events yet.")


def decisions_view(client: ApiClient, run_id: str) -> None:
    rows = [{"When": d["at"], "Gate": d["gate"], "Decision": d["type"], "By": d["user_id"],
             "Comment": d["comment"] or "", "File": d["file"] or "", "Commit": (d["commit_sha"] or "")[:8]}
            for d in client.decisions(run_id)]
    if rows:
        st.dataframe(rows, hide_index=True, alt="Decision history for this run, oldest first")
    else:
        st.caption("No decisions yet.")


def artifacts_view(client: ApiClient, run_id: str) -> None:
    artifact_tabs(client, run_id, ("proposal", "specs", "design", "tasks"))


def diff_view(client: ApiClient, run_id: str) -> None:
    diff = client.diff(run_id)
    if not diff["files"]:
        st.caption("No changes on this run's branch yet.")
        return
    st.dataframe(diff["files"], hide_index=True, alt="Files changed on the run branch with lines added and removed")
    st.code(diff["diff"], language="diff")
    if diff["truncated"]:
        st.caption("Diff truncated.")


# ---- the run panel ---------------------------------------------------------

def run_panel(client: ApiClient, run_id: str) -> None:
    """Header, the card for the current state, and the review tabs. Reruns on a timer while running."""
    try:
        run = client.run(run_id)
        was = st.session_state.get(f"_was_running_{run_id}", False)
        st.session_state[f"_was_running_{run_id}"] = run["state"] == "running"
        if was and run["state"] != "running":
            st.rerun()  # leave the timed fragment and redraw the whole page
        label = STATE_TEXT.get(run["state"], (run["state"], ":material/info:"))
        st.header(run["change_name"])
        st.badge(state_label(run), icon=label[1])
        if run.get("intent"):
            st.caption(f"Intent: {run['intent']}")
        state = run["state"]
        if state == "waiting_gate":
            gate_card(client, run)
        elif state == "waiting_answer":
            question_card(client, run)
        elif state in ("idle", "failed"):
            idle_card(client, run)
        elif state == "running":
            running_card(client, run)
        else:
            st.info(f"This run is {state_label(run).lower()}.")
        view = st.segmented_control("Details", VIEWS, default=VIEWS[0], key=f"view_{run_id}") or VIEWS[0]
        {"Trace": trace_view, "Decisions": decisions_view, "Artifacts": artifacts_view, "Diff": diff_view}[view](client, run_id)
    except ApiError as e:
        st.error(e.message, title="Could not load this run")


def refresh_interval(state: str) -> Optional[int]:
    """Seconds between refreshes: only a running run needs polling."""
    return REFRESH_SECONDS if state == "running" else None


def render_run(client: ApiClient, run_id: str, state: str) -> None:
    """Mount the run panel; poll only while the run is running."""
    st.fragment(run_every=refresh_interval(state))(run_panel)(client, run_id)
