"""Chat Log page: find and reread the conversations the Console recorded. Reading only.

Filters and the list are in the sidebar; the main panel shows the picked conversation turn by turn. The URL (`?session=`) says which one,
so it can be bookmarked. Presentation only: grouping, counts and search all come from the engine's payload (ApiClient).
Logged text is data: messages are shown as Markdown with HTML off, commands and paths as code.
"""

import json
from datetime import datetime
from typing import Any, Optional

import streamlit as st

from openspec_ui.ui.chat_panel import DECISIONS, what
from openspec_ui.ui.client import ApiClient, ApiError
from openspec_ui.ui.shared import LINK_STYLE, get_client, selected, store_groups

ALL = "All"
STATUS = {"done": "Done", "stopped": "Stopped", "error": "Failed"}
BY = {"user": "you answered", "auto": "accepted automatically", "system": "ended by the engine"}
NOT_RECORDED = "Command output and the agent's hidden reasoning are not recorded, so they cannot be shown here."


def when(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")


def tag(text: Any) -> str:
    """Text from the log as an inline code span, so nothing in it is read as markdown."""
    return "`" + str(text).replace("`", "'") + "`"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def tokens(usage: Optional[dict[str, Any]]) -> str:
    names = (("input", "in"), ("output", "out"), ("cache_read", "cache read"), ("cache_write", "cache write"))
    return ", ".join(f"{usage[key]} {label}" for key, label in names if usage and usage.get(key) is not None)


def stores_offered(client: ApiClient) -> dict[str, str]:
    """{checkout path: name} when repos are held by several stores; none when there is one (or the engine cannot list them)."""
    try:
        found = store_groups(client.roadmap_repos())
    except ApiError:
        return {}
    return found if len(found) > 1 else {}


def filters(client: ApiClient) -> dict[str, Any]:
    stores = stores_offered(client)
    store = None
    if stores:
        picked = st.selectbox("Store", [ALL, *stores], format_func=lambda v: v if v == ALL else stores[v], key="log_store")
        store = None if picked == ALL else picked
    options = client.log_sessions(store=store)  # the repos and changes to choose from, of the picked store
    if st.session_state.get("log_repo") not in (None, ALL, *options["repos"]):
        del st.session_state["log_repo"]  # it belongs to another store
    repo = st.selectbox("Repo", [ALL, *options["repos"]], key="log_repo")
    changes = client.log_sessions(None if repo == ALL else repo, store=store)["changes"]  # only those of the picked repo
    if st.session_state.get("log_change") not in (None, ALL, *changes):
        del st.session_state["log_change"]  # it belongs to another repo
    change = st.selectbox("Change", [ALL, *changes], key="log_change")
    since = st.date_input("Active since", value=None, key="log_since")
    q = st.text_input("Search", key="log_q", placeholder="a message, a command, a file path...")
    return {"repo": None if repo == ALL else repo, "change": None if change == ALL else change, "store": store,
            "since": since.isoformat() if since else None, "q": q.strip() or None, "total": client.log_sessions()["total"]}


def show_list(client: ApiClient, found: dict[str, Any], picked: Optional[str]) -> None:
    for s in found["sessions"]:
        label = f"{s['repo']} | {', '.join(s['changes']) or 'no change'} | {when(s['last_active'])} | {plural(s['turns'], 'turn')}"
        if not s["open"]:
            label += " | closed"
        st.page_link("chat_log_page.py", label=selected(label) if s["id"] == picked else label,
                     query_params={"session": s["id"]}, width="stretch")


def show_actions(turn: dict[str, Any]) -> None:
    c = turn["counts"]
    summary = f"{plural(c['actions'], 'action')}, {c['denied']} denied, {c['refused']} refused, {c['auto']} accepted automatically"
    with st.expander(summary):
        if not turn["actions"]:
            st.caption("Nothing was run or asked.")
        for a in turn["actions"]:
            if a["kind"] == "file_edit":
                st.markdown(f"Edit: {tag(a['tool'])}")
                st.code(str(a["path"]), language=None, wrap_lines=True)
            elif a["kind"] == "refused":
                st.markdown(f"Refused, not run: {tag(a['tool'] or '?')}")
                show_input(a["input"] or {})
            elif a["kind"] == "permission_answer":
                st.markdown(f"**{DECISIONS.get(a['decision'], a['decision'])}** ({BY[a['by']]}): {tag(a['tool'])}")
                show_input(a["input"] or {})
            else:
                st.markdown(f"Ran: {tag(a['tool'])}")
                show_input(a["input"] or {})


def show_input(inp: dict[str, Any]) -> None:
    """A command in full, anything else as JSON."""
    if isinstance(inp.get("command"), str):
        st.code(inp["command"], language="bash", wrap_lines=True)
    else:
        st.code(json.dumps(inp, indent=2, ensure_ascii=False), language="json", wrap_lines=True)


def show_turn(number: int, turn: dict[str, Any]) -> None:
    with st.container(border=True):
        parts = [f"Turn {number}", when(turn["at"]), tag(turn["change"] or "no change"), f"phase {tag(turn['phase'] or '?')}"]
        if turn.get("model"):
            parts.append(f"model {tag(turn['model'])}")
        if turn["finished"]:
            parts.append(STATUS.get(turn["status"], "Failed") + (f" in {turn['duration_ms'] / 1000:.0f}s" if turn["duration_ms"] is not None else ""))
            parts.append(tokens(turn["usage"]) or "no token counts reported")
        else:
            parts.append("not finished")
        st.caption(" | ".join(parts))
        if turn["text"] is not None:
            with st.chat_message("user"):
                st.markdown(turn["text"])
        for m in turn["messages"]:
            if m["kind"] == "message":
                with st.chat_message("assistant"):
                    st.markdown(m["text"])
            elif m["kind"] == "error":
                st.error(m["text"])
            elif m["kind"] == "warning":
                st.warning(m["text"])
            else:
                st.caption(("Asked: " if m["kind"] == "question" else "Answered: ") + tag(m["text"]))
        show_actions(turn)


def show_session(client: ApiClient, session_id: str) -> None:
    try:
        session = client.log_session(session_id)
    except ApiError as e:
        st.error(e.message, title="Cannot open the conversation")
        return
    st.subheader(session["repo"])
    st.caption(f"{when(session['started'])} to {when(session['last_active'])} | {plural(session['turns'], 'turn')} | "
               f"{'open' if session['open'] else 'closed'}")
    for number, turn in enumerate(session["turn_list"], 1):
        show_turn(number, turn)
    if not session["turn_list"]:
        st.info("Nothing was recorded in this conversation.")


def render() -> None:
    client = get_client()
    st.html(LINK_STYLE)
    st.title("Chat Log")
    st.caption("Past and open conversations with the agent. " + NOT_RECORDED)
    # a link to the current page leaves `?session=` out of the address after one run, so remember it and put it back
    picked = st.query_params.get("session") or st.session_state.get("log_picked")
    if picked:
        st.session_state["log_picked"] = st.query_params["session"] = picked
    try:
        with st.sidebar:
            chosen = filters(client)
        found = client.log_sessions(chosen["repo"], chosen["change"], chosen["since"], chosen["q"], chosen["store"])
    except ApiError as e:
        st.error(e.message, title="Cannot read the log")
        return
    if not chosen["total"]:
        st.info("No conversation has been recorded yet. Start one in the Console.")
        return
    with st.sidebar:
        st.divider()
        if found["sessions"]:
            st.caption(f"{plural(len(found['sessions']), 'conversation')}, newest activity first")
            show_list(client, found, picked)
        else:
            st.info("Nothing matches these filters.")
    if picked:
        show_session(client, picked)  # stays open while the filters change
    else:
        st.caption("Pick a conversation to read it.")


render()
