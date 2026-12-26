"""The chat in the Console's sidebar. Presentation only: the engine owns the conversation, the turn and every rule.

The transcript polls the engine: every second while a turn runs, every 5 seconds otherwise. The page keeps the messages it
has and asks only for those after the last. When something changed that the page is not showing (a turn, a request, Accept All
or a conversation started in another tab, or a turn ending) the whole page reruns; otherwise it is left alone.
"""

import json
from typing import Any, Optional

import streamlit as st

from openspec_ui.ui.client import ApiClient, ApiError
from openspec_ui.ui.shared import store_name, store_params

DECISIONS = {"once": "Allowed once", "session": "Allowed for this session", "deny": "Denied", "auto": "Accepted automatically"}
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


# the text reaches the script as data, never as part of the page, so nothing in a reply can run
COPY_HTML = '<button type="button" title="Copy this reply (markdown)">\U0001F4CB Copy reply</button>'
COPY_CSS = """button { font: inherit; font-size: 0.85rem; font-weight: 600; cursor: pointer; border-radius: 0.5rem;
  color: var(--st-primary-color); border: 1.5px solid var(--st-primary-color); padding: 0.3rem 0.9rem;
  background: color-mix(in srgb, var(--st-primary-color) 8%, transparent); }
button:hover, button:focus-visible { background: var(--st-primary-color); color: #fff; }"""
COPY_JS = """export default function ({ data, parentElement }) {
  const button = parentElement.querySelector("button");
  button.onclick = async () => {
    try { await navigator.clipboard.writeText(data.text); button.textContent = "Copied"; }
    catch { button.textContent = "Copy failed"; }
    setTimeout(() => { button.textContent = "\\u{1F4CB} Copy reply"; }, 1500);
  };
}"""


def replies(events: list[dict[str, Any]], running: bool) -> dict[int, str]:
    """Each turn's reply, keyed by the seq of its last event; a turn still running has none yet."""
    out: dict[int, str] = {}
    said: list[str] = []
    last = None
    for event in events:
        if event["kind"] == "user" and said:  # the turn before never finished
            out[last] = "\n\n".join(said)
            said = []
        if event["kind"] == "message":
            said.append(event["data"]["text"])
        last = event["seq"]
        if event["kind"] == "finished" and said:
            out[last] = "\n\n".join(said)
            said = []
    if said and not running:
        out[last] = "\n\n".join(said)
    return out


def copy_button(text: str, key: str) -> None:
    component = st.components.v2.component("copy_reply", html=COPY_HTML, css=COPY_CSS, js=COPY_JS)
    component(data={"text": text}, key=key)


def reply(client: ApiClient, repo: str, ask_id: str, **answer: Any) -> None:
    try:
        client.chat_answer(repo, ask_id, **answer)
    except ApiError as e:
        st.session_state["chat_error"] = e.message
    st.rerun(scope="app")


# fixed text only: nothing from the agent or the user may go into this
WORKING = """<style>
@keyframes hourglass { 0%, 35% { transform: rotate(0deg) } 65%, 100% { transform: rotate(180deg) } }
.hourglass { display: inline-block; font-size: 1.4rem; animation: hourglass 1.6s ease-in-out infinite; }
</style><span class="hourglass">&#x23F3;</span> Working..."""


def show_permission(client: ApiClient, repo: str, item: dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown(f"Allow **{item['tool']}**?")
        inp = item["input"]
        text = inp["command"] if "command" in inp else json.dumps(inp, indent=2)  # in full
        st.code(text, language="bash" if "command" in inp else "json", wrap_lines=True)
        if found := item.get("destructive"):
            st.warning(f"Looks destructive (`{found.replace('`', chr(39))}`), so it waits for you.")
        choices = (("session", "Allow session"), ("once", "Allow once"), ("deny", "Deny"))
        for column, (decision, label) in zip(st.container(key="answers").columns([5, 4, 3], gap="xxsmall"), choices):
            if column.button(label, key=f"chat_{decision}_{item['id']}", width="stretch",
                             help="Do not ask again for this command or file in this conversation" if decision == "session" else None,
                             type="primary" if decision == "session" else "secondary"):
                reply(client, repo, item["id"], decision=decision)


def question_form(item: dict[str, Any], prefix: str) -> Optional[dict[str, str]]:
    """The questions with their options and a box for own words; returns the answers once sent. `prefix` keeps the same
    question apart in the chat and in the Decisions view."""
    with st.container(border=True):
        answers = {}
        for n, question in enumerate(item["questions"]):
            key = f"{prefix}_q_{item['id']}_{n}"
            labels = [o["label"] for o in question.get("options", [])]
            help_text = "\n".join(f"- {o['label']}: {o.get('description', '')}" for o in question.get("options", []))
            if question.get("multiSelect"):
                picked = st.multiselect(question["question"], labels, key=key, help=help_text or None)
            else:
                choice = st.radio(question["question"], [*labels, OTHER], key=key, index=None, help=help_text or None)
                picked = [choice] if choice and choice != OTHER else []
            typed = st.text_input("Your own answer", key=f"{key}_other").strip()
            answers[question["question"]] = ", ".join([*picked, typed] if typed else picked)
        return answers if st.button("Send answer", key=f"{prefix}_answer_{item['id']}", width="stretch") else None


def show_question(client: ApiClient, repo: str, item: dict[str, Any]) -> None:
    if (answers := question_form(item, "chat")) is not None:
        reply(client, repo, item["id"], answers=answers)


IDLE_POLL, RUNNING_POLL = 5.0, 1.0


def chat_view(client: ApiClient, repo: str, change: Optional[str]) -> dict[str, Any]:
    """The chat view with every message of the conversation. Earlier messages come from this session's copy; only the ones
    after the last are fetched, and a different conversation starts over."""
    key = f"chat_events_{repo}"
    kept = st.session_state.get(key) or {"session": None, "events": []}
    last = kept["events"][-1]["seq"] if kept["events"] else -1
    view = client.chat(repo, change, after=last)
    if view["session"] != kept["session"]:
        kept = {"session": view["session"], "events": []}
        if last != -1:
            view = client.chat(repo, change)  # the first fetch skipped the start of a new conversation
    kept["events"] = [*kept["events"], *view["events"]]
    st.session_state[key] = kept
    return {**view, "events": kept["events"]}


def summary(view: dict[str, Any]) -> dict[str, Any]:
    return {"session": view["session"], "last_seq": view.get("last_seq", -1), "running": view["running"],
            "accept_all": view.get("accept_all"), "pending": [p["id"] for p in view["pending"]],
            "decisions": view.get("decisions"),  # how many wait: shown in the view picker
            "others": view.get("others")}  # turns of the repo's other changes


def changed(seen: dict[str, Any], now: dict[str, Any]) -> bool:
    """Whether the page is out of date. A running turn redraws its own transcript, so only what lies outside it counts."""
    keys = ("session", "running", "accept_all", "decisions", "others") if seen["running"] else tuple(seen)
    return any(seen.get(k) != now.get(k) for k in keys)


def transcript(client: ApiClient, repo: str, change: Optional[str]) -> None:
    try:
        view = chat_view(client, repo, change)
    except ApiError as e:
        st.error(e.message, title="Cannot read the chat")
        return
    seen = st.session_state.get(f"chat_seen_{repo}")
    if seen and changed(seen, summary(view)):
        st.rerun(scope="app")  # something happened elsewhere or the turn ended: draw the page again
    branch = f" · branch `{view['branch']}`" if view.get("branch") else ""
    st.markdown(f"**{change or 'No change selected'}** · phase: {view['phase']}{branch}")
    if "last_seq" not in view:  # the page takes new code at once; the engine only when restarted
        st.warning("The engine is older than this page. Restart `openspec-console serve` when no turn is running.")
    if view["warning"]:
        st.warning(view["warning"])
    for overlap in view.get("warnings") or []:
        st.warning(overlap)
    show_queue(view.get("queue"))
    with st.container(height=420, key="chat_log", autoscroll=True):
        if not view["events"]:
            st.caption("Ask about the repo, or type a skill such as `/openspec-explore`.")
        answered = replies(view["events"], view["running"])
        for event in view["events"]:
            show_event(event)
            if event["seq"] in answered:
                copy_button(answered[event["seq"]], f"copy_{view['session']}_{event['seq']}")
    for item in view["pending"]:
        (show_question if item["kind"] == "question" else show_permission)(client, repo, item)
    if view["running"] and not view["pending"]:
        st.caption(WORKING, unsafe_allow_html=True)


ACCEPT_ALL_HELP = ("Run commands and file edits of this conversation without asking, except ones that look destructive (rm, SQL "
                   "delete, forced push...). That check can miss things, and nothing is undone for you. Questions still wait. "
                   "Off again after New conversation or an engine restart.")


SYNC_NOW_HELP = ("Archive: sync the change's specs into the main specs without asking first (for each change of a ticked "
                 "batch too). Only that question; permission requests are Accept All's, and anything else still waits. "
                 "Off again after New conversation or an engine restart.")


def set_sync_now(client: ApiClient, repo: str, change: Optional[str]) -> None:
    try:
        client.chat_sync_now(repo, st.session_state[f"chat_sync_now_{repo}"], change)
    except ApiError as e:
        st.session_state["chat_error"] = e.message


def set_accept_all(client: ApiClient, repo: str, change: Optional[str]) -> None:
    try:
        client.chat_accept_all(repo, st.session_state[f"chat_accept_all_{repo}"], change)
    except ApiError as e:
        st.session_state["chat_error"] = e.message


QUEUE_MARK = {"waiting": "waiting", "running": "running", "done": "done", "failed": "failed", "stopped": "stopped",
              "skipped": "skipped", "not_run": "not run"}


def show_queue(queue: Optional[dict[str, Any]]) -> None:
    """Progress of Apply or Archive on several changes, and where it ended."""
    if not queue:
        return
    doing, noun = ("Archiving", "Archive") if queue.get("action") == "archive" else ("Applying", "Apply")
    if queue["active"]:
        current = next((i["change"] for i in queue["items"] if i["state"] == "running"), "")
        st.markdown(f"**{doing} {queue['position']} of {queue['total']}:** {current}")
    else:
        st.markdown(f"**{noun} of {queue['total']} changes ended.** {queue['reason'] or ''}".strip())
    st.caption(" | ".join(f"{i['change']}: {QUEUE_MARK.get(i['state'], i['state'])}" for i in queue["items"]))
    for item in queue["items"]:
        if item["state"] == "skipped":
            st.caption(f"Skipped {item['change']}: {item['reason']}")


BATCH_WAITS = "Accept All is off, so the queue will wait at each permission request and question."


BATCH_STATE = {"apply": "active", "archive": "complete"}  # the state of the ticked changes each button acts on
BATCH_WORD = {"apply": ("Apply", "in progress"), "archive": ("Archive", "ready to archive")}


def batch_hint(action: str, ticked: dict[str, str]) -> tuple[list[str], str]:
    """The ticked changes `action` acts on, and what its hover text says."""
    verb, word = BATCH_WORD[action]
    mine = [n for n, state in ticked.items() if state == BATCH_STATE[action]]
    if not mine:
        return mine, f"None of the ticked changes is {word}"
    hint = (f"{verb} {len(mine)} change{'s' if len(mine) > 1 else ''} one after another, in a new conversation each "
            f"and after those they must start after: {', '.join(mine)}")
    others = [n for n in ticked if n not in mine]
    return mine, hint + (f". Skipped, not {word}: {', '.join(others)}" if others else "")


def show_actions(client: ApiClient, repo: str, change: Optional[str], view: dict[str, Any], ready: bool,
                 ticked: Optional[dict[str, str]] = None) -> None:
    """The workflow buttons, the one that fits the phase highlighted. `ready`: a turn can start. `ticked`: the changes ticked
    in the list, in list order, each with its state; with two or more, Apply works through the ticked in-progress ones and
    Archive through the ticked ready-to-archive ones, one after another, in the engine's order."""
    *steps, save = view["actions"]
    ticked = ticked or {}
    batch = len(ticked) >= 2
    clicked, name = None, None
    for column, action in zip(st.container(key="actions").columns(len(steps), gap="xxsmall"), steps):
        together = batch and action["id"] in BATCH_STATE
        mine, hint = batch_hint(action["id"], ticked) if together else ([], action["hint"])
        usable = bool(mine) if together else action["enabled"]
        if column.button(action["label"], key=f"act_{action['id']}", help=hint, width="stretch",
                         disabled=not (ready and usable), type="primary" if action["suggested"] else "secondary"):
            clicked = action["id"]
    left, right, sync = st.container(key="extras").columns([9, 6, 6], gap="xxsmall", vertical_alignment="center")
    with left.popover(save["label"], help=save["hint"], disabled=not (ready and save["enabled"]), width="stretch"):
        typed = st.text_input("Change to save into", value=change or "", key=f"act_name_{repo}_{change}", placeholder="add-something")
        if st.button("Save", key="act_save", width="stretch"):
            clicked, name = save["id"], typed
    # usable while a turn runs; the engine holds the setting, so the page shows what is really in force
    current = "accept_all" in view  # an engine started before this setting existed does not send it
    st.session_state[f"chat_accept_all_{repo}"] = view.get("accept_all", False)
    right.toggle("Accept All", key=f"chat_accept_all_{repo}", help=ACCEPT_ALL_HELP, on_change=set_accept_all,
                 args=(client, repo, change), disabled=not (current and view["path"] and not view["missing"]))
    has_sync = "sync_now" in view
    st.session_state[f"chat_sync_now_{repo}"] = view.get("sync_now", False)
    sync.toggle("Sync Now", key=f"chat_sync_now_{repo}", help=SYNC_NOW_HELP, on_change=set_sync_now,
                args=(client, repo, change), disabled=not (has_sync and view["path"] and not view["missing"]))
    if not current:
        st.caption("Restart `openspec-console serve` to use Accept All.")
    elif not has_sync:
        st.caption("Restart `openspec-console serve` to use Sync Now.")
    elif view["accept_all"]:
        st.warning("Accept All is on: commands run without asking, unless they look destructive.")
    elif batch:
        st.caption(BATCH_WAITS)
    if clicked:
        try:
            if clicked in BATCH_STATE and batch:
                client.chat_batch(repo, list(ticked), change, clicked)
            else:
                client.chat_action(repo, clicked, change, name)
        except ApiError as e:
            st.session_state["chat_error"] = e.message
        st.rerun()


def show_others(repo: str, others: Optional[list[dict[str, Any]]]) -> None:
    """The repo's other changes with a turn, each a link to its conversation; those that wait for an answer say so."""
    for other in others or []:
        name = other["change"]
        extra = store_params(repo)
        params = {**extra, "repo": repo, "view": "changes", "item": name} if name else {**extra, "repo": repo, "view": "milestones"}
        label = f"**{name or 'No change selected'}** " + ("waits for your answer" if other["waiting"] else "is running")
        st.page_link("console_page.py", label=label, query_params=params, icon="\u2753" if other["waiting"] else "\u23F3")


def show_chat(client: ApiClient, repo: str, change: Optional[str], ticked: Optional[dict[str, str]] = None) -> None:
    """Call inside `with st.sidebar`."""
    try:
        view = chat_view(client, repo, change)
    except ApiError as e:
        st.error(e.message, title="Cannot read the chat")
        return
    running = view["running"]
    st.session_state[f"chat_seen_{repo}"] = summary(view)
    if message := st.session_state.pop("chat_error", None):
        st.error(message)
    show_others(repo, view.get("others"))
    available = bool(view["path"]) and not view["missing"]
    show_actions(client, repo, change, view, available and not running, ticked)
    st.fragment(run_every=RUNNING_POLL if running else IDLE_POLL)(transcript)(client, repo, change)
    if not available:
        st.info(f"`{repo}` is registered, but where its code is has not been recorded, so the chat is off. "
                f"Run `{store_name(client)} register <path to the {repo} code>`.")
    message = st.chat_input("Message the agent", key=f"chat_input_{repo}", disabled=running or not available)
    left, right = st.columns([2, 3])
    stop = left.button("Stop", key="chat_stop", disabled=not running, width="stretch")
    new = right.button("New conversation", key="chat_new", disabled=running or not view["session"], width="stretch")
    try:
        if message:
            client.chat_send(repo, message, change)
        if stop:
            client.chat_stop(repo, change)
        if new:
            client.chat_new(repo, change)
    except ApiError as e:
        st.session_state["chat_error"] = e.message
    if message or stop or new:
        st.rerun()
