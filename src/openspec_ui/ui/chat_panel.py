"""The chat in the Console's sidebar. Presentation only: the engine owns the conversation, the turn and every rule.

While a turn runs, the transcript polls the engine; when it ends the whole page reruns, so the documents are read again.
"""

import json
from typing import Any, Optional

import streamlit as st

from openspec_ui.ui.client import ApiClient, ApiError

DECISIONS = {"once": "Allowed once", "session": "Allowed for this session", "deny": "Denied"}
OTHER = "Other (type below)"


def what(tool: str, inp: dict[str, Any]) -> str:
    """One line saying what a tool call is about."""
    target = inp.get("command") or inp.get("file_path") or inp.get("pattern") or inp.get("description") or ""
    line = " ".join(str(target).split())
    return f"{tool}: {line[:100]}{'...' if len(line) > 100 else ''}" if line else tool


def action(line: str) -> None:
    """One line of what the agent did; as code, so nothing in it is read as markdown."""
    st.caption("`" + line.replace("`", "'") + "`")


def show_event(event: dict[str, Any]) -> None:
    kind, data = event["kind"], event["data"]
    if kind == "user":
        with st.chat_message("user"):
            st.markdown(data["text"])
    elif kind == "message":
        with st.chat_message("assistant"):
            st.markdown(data["text"])
    elif kind == "tool_call":
        action(what(data["tool"], data.get("input") or {}))
    elif kind == "file_edit":
        action(f"{data['tool']}: {data.get('path')}")
    elif kind == "permission_answer":
        action(f"{DECISIONS.get(data['decision'], data['decision'])}: {what(data['tool'], data.get('input') or {})}")
    elif kind == "question":
        action("Asked: " + " / ".join(q.get("question", "") for q in data.get("questions", [])))
    elif kind == "answer":
        action("Answered: " + " / ".join(str(a) for a in data.get("answers", {}).values()))
    elif kind == "refused":
        st.warning(f"Not run, it was refused: {what(data.get('tool') or '?', data.get('input') or {})}")
    elif kind == "error":
        st.error(data.get("reason", "the agent failed"))
    elif kind == "warning":
        st.warning(data.get("reason", ""))
    elif kind == "finished":
        seconds = (data.get("duration_ms") or 0) / 1000
        word = {"done": "Done", "stopped": "Stopped"}.get(data.get("status"), "Failed")
        st.caption(f"{word} in {seconds:.0f}s")


def reply(client: ApiClient, repo: str, ask_id: str, **answer: Any) -> None:
    try:
        client.chat_answer(repo, ask_id, **answer)
    except ApiError as e:
        st.session_state["chat_error"] = e.message
    st.rerun(scope="app")


def show_permission(client: ApiClient, repo: str, item: dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown(f"Allow **{item['tool']}**?")
        inp = item["input"]
        text = inp["command"] if "command" in inp else json.dumps(inp, indent=2)  # in full
        st.code(text, language="bash" if "command" in inp else "json", wrap_lines=True)
        for decision, label in (("once", "Allow once"), ("session", "Allow for this session"), ("deny", "Deny")):
            if st.button(label, key=f"chat_{decision}_{item['id']}", width="stretch"):
                reply(client, repo, item["id"], decision=decision)


def show_question(client: ApiClient, repo: str, item: dict[str, Any]) -> None:
    with st.container(border=True):
        answers = {}
        for n, question in enumerate(item["questions"]):
            key = f"chat_q_{item['id']}_{n}"
            labels = [o["label"] for o in question.get("options", [])]
            help_text = "\n".join(f"- {o['label']}: {o.get('description', '')}" for o in question.get("options", []))
            if question.get("multiSelect"):
                picked = st.multiselect(question["question"], labels, key=key, help=help_text or None)
            else:
                choice = st.radio(question["question"], [*labels, OTHER], key=key, index=None, help=help_text or None)
                picked = [choice] if choice and choice != OTHER else []
            typed = st.text_input("Your own answer", key=f"{key}_other").strip()
            answers[question["question"]] = ", ".join([*picked, typed] if typed else picked)
        if st.button("Send answer", key=f"chat_answer_{item['id']}", width="stretch"):
            reply(client, repo, item["id"], answers=answers)


def transcript(client: ApiClient, repo: str, change: Optional[str], was_running: bool) -> None:
    try:
        view = client.chat(repo, change)
    except ApiError as e:
        st.error(e.message, title="Cannot read the chat")
        return
    if was_running and not view["running"]:
        st.rerun(scope="app")  # the turn has ended: read the documents again
    st.markdown(f"**{change or 'No change selected'}** · phase: {view['phase']}")
    if view["warning"]:
        st.warning(view["warning"])
    with st.container(height=420, key="chat_log", autoscroll=True):
        if not view["events"]:
            st.caption("Ask about the repo, or type a skill such as `/openspec-explore`.")
        for event in view["events"]:
            show_event(event)
    for item in view["pending"]:
        (show_question if item["kind"] == "question" else show_permission)(client, repo, item)
    if view["running"] and not view["pending"]:
        st.caption("Working...")


def show_chat(client: ApiClient, repo: str, change: Optional[str]) -> None:
    """Call inside `with st.sidebar`."""
    try:
        view = client.chat(repo, change)
    except ApiError as e:
        st.error(e.message, title="Cannot read the chat")
        return
    running = view["running"]
    if message := st.session_state.pop("chat_error", None):
        st.error(message)
    st.fragment(run_every=1.0 if running else None)(transcript)(client, repo, change, running)
    available = bool(view["path"]) and not view["missing"]
    if not available:
        st.info(f"`{repo}` is registered, but where its code is has not been recorded, so the chat is off. "
                f"Run `graph-store register <path to the {repo} code>`.")
    message = st.chat_input("Message the agent", key=f"chat_input_{repo}", disabled=running or not available)
    left, right = st.columns([2, 3])
    stop = left.button("Stop", key="chat_stop", disabled=not running, width="stretch")
    new = right.button("New conversation", key="chat_new", disabled=running or not view["session"], width="stretch")
    try:
        if message:
            client.chat_send(repo, message, change)
        if stop:
            client.chat_stop(repo)
        if new:
            client.chat_new(repo)
    except ApiError as e:
        st.session_state["chat_error"] = e.message
    if message or stop or new:
        st.rerun()
