"""Console page: a repo's milestones, its specs and changes with their documents, and a chat with the agent.

The repo controls, view picker and chat are in the sidebar. Specs and Changes show a list beside the picked entry's documents.
The URL (`?repo=&view=&item=`) says what is shown, so it can be bookmarked; entries are links. The change picked
in the Changes view is the one the chat is about; in a repo cloned from a URL it has a conversation and a worktree of its own.

Presentation only. Every state, count and total comes from the engine's payload (ApiClient); nothing is computed here.
"""

import re
from datetime import datetime
from typing import Any, Optional

import streamlit as st

from openspec_ui.ui.chat_panel import question_form, show_chat
from openspec_ui.ui.client import ApiClient, ApiError
from openspec_ui.ui.shared import (LINK_STYLE, get_client, resolve_link, selected, store_groups, store_name,  # noqa: F401
                                   store_params)

STATE_TEXT = {
    "planned": "planned",
    "active": "in progress",
    "complete": "ready to archive (not done)",
    "archived": "done (archived)",
}
CHANGE_EMOJI = {"archived": "✅", "complete": "📦", "active": "🚧", "planned": "🗓️"}
SPEC_EMOJI = {"published": "✅", "modifying": "🚧", "draft": "📝"}
VIEWS = {"milestones": "Milestones", "specs": "Specs", "changes": "Changes", "decisions": "Decisions"}
DECISION_EMOJI = {"pending": "❓", "answered": "💬", "approved": "✅"}
CHANGE_TABS = ("proposal", "design", "tasks")


def item_row(item: dict[str, Any], priority: Optional[str] = None) -> dict[str, Any]:
    tasks = item["tasks"]
    row = {"Item": item["change"], "State": STATE_TEXT.get(item["state"], item["state"]),
           "Tasks": f"{tasks['done']}/{tasks['total']}" if tasks["total"] else "-"}
    if priority:
        row.update(Priority=priority, Size=item["size"] or "-")
    return row


def remaining_text(remaining: dict[str, int]) -> str:
    return ", ".join(f"{count} {size}" for size, count in remaining.items() if count) or "nothing"


def show_milestone(milestone: dict[str, Any]) -> None:
    progress = milestone["progress"]
    st.subheader(milestone["id"])
    about = [milestone["goal"], milestone["target"] and f"target {milestone['target']}"]
    if any(about):
        st.caption(" | ".join(a for a in about if a))
    done, total = progress["must_done"], progress["must_total"]
    st.progress(done / total if total else 0.0)
    st.markdown(f"Must: {done} of {total} done. Optional: {progress['optional_done']} of {progress['optional_total']} done.")
    st.markdown(f"Remaining must: {remaining_text(progress['remaining']['must'])}. "
                f"Remaining optional: {remaining_text(progress['remaining']['optional'])}.")
    rows = [item_row(i, key) for key in ("must", "optional") for i in milestone[key]]
    if rows:
        st.dataframe(rows, hide_index=True, column_order=("Item", "Priority", "State", "Tasks", "Size"),
                     alt=f"Items of milestone {milestone['id']}")


def show_milestones(roadmap: dict[str, Any]) -> None:
    if roadmap["milestones"]:
        for milestone in roadmap["milestones"]:
            show_milestone(milestone)
    else:
        st.info("No milestones yet. Add them in `openspec/milestones.yaml` in this repo's OpenSpec root, then click Refresh.")
    st.subheader("Unassigned changes")
    unassigned = [item_row(i) for i in roadmap["unassigned"]]
    if unassigned:
        st.dataframe(unassigned, hide_index=True, alt="Changes that belong to no milestone")
    else:
        st.caption("Every change belongs to a milestone.")


def link(label: str, repo: str, view: str, item: Optional[str] = None, **kwargs: Any) -> None:
    params = {**store_params(repo), "repo": repo, "view": view} | ({"item": item} if item else {})
    st.page_link("console_page.py", label=label, query_params=params, **kwargs)


def tick_key(name: str) -> str:
    return f"batch_tick_{name}"


def pick(view: str, repo: str, entries: dict[str, str], tickable: Optional[dict[str, str]] = None,
         progress: Optional[dict[str, str]] = None, titles: Optional[dict[str, str]] = None) -> str:
    """The list pane: one link per entry, with a checkbox before those in `tickable` (name -> the verb it is ticked for);
    returns the name in the URL, or the first.
    `titles`: what to show for a name, when it is not the name itself."""
    picked = st.query_params.get("item")
    if picked not in entries:
        picked = next(iter(entries))
    st.query_params["item"] = picked  # a click on a link to the same page does not update the address bar by itself
    with st.container(height=650, border=False, gap="xxsmall", key="roadmap_list"):
        for name, emoji in entries.items():
            title = titles[name] if titles else name
            text = f"{emoji} {selected(title) if name == picked else title}"
            if progress and progress.get(name, "-") != "-":
                text += f" ({progress[name]})"
            if not tickable:
                link(text, repo, view, name)
                continue
            box, label = st.columns([1, 7], gap="xxsmall", vertical_alignment="center")
            if name in tickable:
                box.checkbox(f"{tickable[name]} {name} together with the other ticked changes", key=tick_key(name), label_visibility="collapsed")
            with label:
                link(text, repo, view, name)
    return picked


def when(iso: Optional[str]) -> str:
    """A time of an entry, which may have been written by hand."""
    try:
        return datetime.fromisoformat(iso or "").astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso or "an unknown time"


def document_actions(client: ApiClient, repo: str, change: str, document: dict[str, Any], is_open: bool, broken: bool) -> None:
    """Request change and Approve for one document, as links above its text. `broken`: the decisions cannot be read."""
    key = f"{repo}_{change}_{document['label']}"
    approval = document.get("approval")
    with st.container(horizontal=True, vertical_alignment="center", gap="medium", key=f"doc_actions_{key}"):
        comment, sent = "", False
        if is_open:
            draft = f"doc_comment_{key}_{st.session_state.get(f'doc_sent_{key}', 0)}"  # a new, empty box after each one sent
            with st.popover("Request change", type="tertiary"):
                comment = st.text_area("What should change?", key=draft)
                sent = st.button("Send to the agent", key=f"doc_request_{key}")
        approve = ("fingerprint" in document and not broken and (approval is None or approval["changed"])
                   and st.button("Approve", key=f"doc_approve_{key}", type="tertiary",
                                 help="Optional: records that you approved this document as it is now. Nothing waits for it."))
        if approval:
            by = f"{when(approval['at'])} by {approval['by'] or 'someone'}"
            st.caption(f"Changed since it was approved on {by}" if approval["changed"] else f"Approved on {by}")
    if not (sent or approve):
        return
    try:
        if sent:
            client.request_change(repo, change, document["label"], comment)
            st.session_state[f"doc_sent_{key}"] = st.session_state.get(f"doc_sent_{key}", 0) + 1
        else:
            client.approve(repo, change, document["label"], document["fingerprint"])
    except ApiError as e:
        st.error(e.message)
        return
    st.rerun()


def show_worktree(client: ApiClient, repo: str, change: str, path: str) -> None:
    """Removing the worktree of an archived change: a look at what would go with it, then a yes."""
    key = f"worktree_{repo}_{change}"
    found = st.session_state.get(key)
    try:
        if found is None:
            if st.button("Remove worktree", key=f"{key}_check", type="tertiary",
                         help=f"This change still has its own folder, {path}. Looks whether it can go; nothing is removed yet."):
                st.session_state[key] = client.worktree_check(repo, change)
                st.rerun()
            return
        with st.container(border=True):
            if found["allowed"]:
                st.markdown(f"Remove `{found['path']}` and its local branch? The pull request is merged.")
                if found["lost"]:
                    st.warning("These files are not in git and will be deleted with it: " + ", ".join(f"`{f}`" for f in found["lost"]))
            else:
                st.warning(f"The worktree is kept. {found['reason']}")
                if found["by_hand"]:
                    st.caption("If you know that the work is merged, remove it yourself:")
                    st.code("\n".join(found["by_hand"]), language="bash", wrap_lines=True)
            with st.container(horizontal=True):
                yes = found["allowed"] and st.button("Remove it", key=f"{key}_yes", type="primary")
                no = st.button("Keep it" if found["allowed"] else "Close", key=f"{key}_no")
        if yes:
            del st.session_state[key]
            client.worktree_remove(repo, change, found["lost"])
        if yes or no:
            st.session_state.pop(key, None)
            st.rerun()
    except ApiError as e:
        st.error(e.message, title="The worktree was not removed")


def show_documents(client: ApiClient, repo: str, kind: str, name: str, is_open: bool = False) -> None:
    try:
        payload = client.roadmap_document(repo, kind, name)
    except ApiError as e:
        st.error(e.message, title="Cannot read the documents")
        return
    documents, broken = payload["documents"], payload.get("decisions_error")
    if broken:
        st.warning(f"Approvals cannot be shown or added. {broken}")
    if payload.get("worktree") and not is_open:
        show_worktree(client, repo, name, payload["worktree"])
    found = {d["label"]: d for d in documents}
    # a change always offers proposal, design and tasks, so an unwritten one is visible as such
    # exploration notes come first, as they do in the work, but only when there are some
    first = [label for label in ("explore",) if label in found] + list(CHANGE_TABS)
    labels = [*first, *(label for label in found if label not in first)] if kind == "change" else list(found)
    if not labels:
        st.caption("No documents.")
        return
    default = None
    if kind == "change":  # a change is followed by its tasks; until they are written, its exploration notes are what there is
        default = "explore" if "explore" in found and "tasks" not in found else "tasks"
    for tab, label in zip(st.tabs(labels, default=default, key=f"roadmap_tabs_{kind}_{name}"), labels):
        document = found.get(label)
        with tab:
            if document is None:
                st.caption("Not written yet.")
            elif document["text"] is None:
                st.warning(f"`{document['path']}` is no longer there. Click Refresh.")
            else:
                if kind == "change":
                    document_actions(client, repo, name, document, is_open, bool(broken))
                st.markdown(document["text"])


def show_specs(client: ApiClient, repo: str, roadmap: dict[str, Any]) -> None:
    specs = {s["id"]: s for s in roadmap["specs"]}
    if not specs:
        st.caption("No specs yet.")
        return
    emoji = {name: SPEC_EMOJI["draft" if s["state"] == "draft" else "modifying" if s["modified_by"] else "published"]
             for name, s in specs.items()}
    st.caption(f"{SPEC_EMOJI['published']} published  {SPEC_EMOJI['modifying']} published, being modified  "
               f"{SPEC_EMOJI['draft']} draft")
    left, right = st.columns([1, 4])
    with left:
        name = pick("specs", repo, emoji)
    with right:
        spec = specs[name]
        st.subheader(name)
        about = [spec["state"], spec["changes"] and f"changes: {', '.join(spec['changes'])}",
                 spec["modified_by"] and f"being modified by: {', '.join(spec['modified_by'])}"]
        st.caption(" | ".join(a for a in about if a))
        show_documents(client, repo, "spec", name)


TICK_VERB = {"active": "Apply", "complete": "Archive"}  # the states that have a checkbox, and what ticking one is for
GROUP_ORDER = ("active", "complete", "planned", "archived")  # in progress first, archived last


def natural(name: str) -> list:
    """Sort key for alphanumeric order: add-2 comes before add-10."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def grouped(changes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The changes by state group, each group in alphanumeric order. A state not listed goes after the others."""
    rank = {state: n for n, state in enumerate(GROUP_ORDER)}
    ordered = sorted(changes, key=lambda c: (rank.get(c["state"], len(rank)), natural(c["change"])))
    return {c["change"]: c for c in ordered}


def show_changes(client: ApiClient, repo: str, roadmap: dict[str, Any]) -> Optional[str]:
    """Returns the picked change."""
    changes = grouped(roadmap["changes"])
    if not changes:
        st.caption("No changes yet.")
        return None
    st.caption("  ".join(f"{CHANGE_EMOJI[state]} {text}" for state, text in STATE_TEXT.items()))
    left, right = st.columns([1, 4])
    tickable = {n: TICK_VERB[c["state"]] for n, c in changes.items() if c["state"] in TICK_VERB}
    with left:
        name = pick("changes", repo, {n: CHANGE_EMOJI.get(c["state"], "") for n, c in changes.items()}, tickable,
                    {n: item_row(c)["Tasks"] for n, c in changes.items() if c["state"] != "planned"})
    # in the list's order, which is the order they run in; the state says which button acts on a change
    st.session_state["batch_ticked"] = {n: changes[n]["state"] for n in tickable if st.session_state.get(tick_key(n))}
    with right:
        change = changes[name]
        row = item_row(change)
        st.subheader(name)
        about = [row["State"], f"tasks {row['Tasks']}", change["milestone"] and f"milestone {change['milestone']}"]
        st.caption(" | ".join(a for a in about if a))
        if change["state"] == "planned":
            st.info("Planned in `milestones.yaml`; the change has not been created yet.")
        else:
            show_documents(client, repo, "change", name, is_open=change["state"] != "archived")
    return name


def plain(text: str, limit: int = 60) -> str:
    """Text of an entry as one short line of a link, with nothing in it read as markdown."""
    line = " ".join(text.split())
    line = line[:limit] + ("..." if len(line) > limit else "")
    return re.sub(r"([\\`*_{}\[\]()#+\-!|:$~<>])", r"\\\1", line)


def decision_title(entry: dict[str, Any]) -> str:
    what = entry["questions"][0]["question"] if entry["questions"] else f"{entry['document'] or 'decision'} {entry['status']}"
    return plain(f"{entry['change']}: {what}" if entry["change"] else what)


def show_decision(client: ApiClient, repo: str, entry: dict[str, Any]) -> None:
    about = [entry["status"], f"change {entry['change'] or 'none'}", entry["stage"] and f"stage {entry['stage']}",
             entry["document"] and f"document {entry['document']}", entry["asked_by"] and f"asked by {entry['asked_by']}",
             entry["asked_at"] and f"asked {when(entry['asked_at'])}"]
    st.caption(" | ".join(plain(a, 200) for a in about if a))
    if entry["status"] == "pending":
        if not entry["conversation"]:
            st.caption("Written outside the Console: your answer is recorded in the file, and no agent is started.")
        for question in entry["questions"]:
            for option in (o for o in question["options"] if o["description"]):  # the choices themselves are in the form
                st.markdown(f"- **{plain(option['label'], 200)}** {plain(option['description'], 1000)}")
        if (answers := question_form(entry, "decision")) is not None:
            try:
                client.decide(repo, entry["id"], answers)
            except ApiError as e:
                st.error(e.message)
                return
            st.rerun()
        return
    answers = entry["answers"] or {}
    for question in entry["questions"]:
        st.markdown(f"**{plain(question['question'], 2000)}**")
        if question["question"] in answers:
            st.markdown(plain(answers[question["question"]], 5000))
    if not entry["questions"]:
        for answer in answers.values():
            st.markdown(plain(answer, 5000))
    if entry["comment"]:
        st.markdown(plain(entry["comment"], 5000))
    st.caption(f"{entry['status'].capitalize()} on {when(entry['at'])} by {entry['by'] or 'someone'}")


def show_decisions(client: ApiClient, repo: str) -> None:
    try:
        found = client.decisions(repo)
    except ApiError as e:
        st.error(e.message, title="Cannot read the decisions")
        return
    st.caption(f"{found['path']}")
    if found["error"]:
        st.error(found["error"], title="The decisions file cannot be used")
        st.caption("It is left as it is. Fix it to see and add decisions.")
        return
    entries = {e["id"]: e for e in found["entries"]}
    if not entries:
        st.info("No decisions yet. The agent's questions and your approvals are listed here.")
        return
    st.caption("  ".join(f"{emoji} {status}" for status, emoji in DECISION_EMOJI.items()))
    left, right = st.columns([1, 3])
    with left:
        picked = pick("decisions", repo, {i: DECISION_EMOJI[e["status"]] for i, e in entries.items()},
                      titles={i: decision_title(e) for i, e in entries.items()})
    with right:
        show_decision(client, repo, entries[picked])


def current_view() -> str:
    view = st.query_params.get("view")
    return view if view in VIEWS else "milestones"


def open_view(repo: str) -> None:
    st.query_params.pop("item", None)
    st.query_params.update({**store_params(repo), "repo": repo, "view": st.session_state["roadmap_view"]})


def ask_snapshot() -> None:
    st.session_state["snapshot_asked"] = True  # runs before the page does, so the main panel saves first and then reads


def snapshot_form(repo: str) -> None:
    """Rarely used, so it sits at the bottom of the sidebar."""
    st.divider()
    with st.form("snapshot", border=False):
        field, button = st.columns([4, 1], vertical_alignment="bottom")
        with field:
            st.text_input("Snapshot name", key="roadmap_snapshot_name", placeholder="mvp-1",
                          help="Keeps a dated copy in openspec/roadmaps/. It is never overwritten.")
        with button:
            st.form_submit_button("\U0001F4F7", key="roadmap_snapshot", disabled=not repo, help="Snapshot", on_click=ask_snapshot)


def ask_reload() -> None:
    st.session_state["repo_reload_asked"] = True


def pick_store(firsts: dict[str, str]) -> None:
    """A new store selects its first repo, and what was open in the old one is dropped."""
    st.session_state["roadmap_repo"] = firsts[st.session_state["roadmap_store"]]
    st.query_params.pop("item", None)


def sidebar(client: ApiClient) -> tuple[str, bool]:
    """(repo, refresh clicked). The repo is '' until a registered one is chosen."""
    st.subheader("OpenSpec Console")
    reload = st.session_state.pop("repo_reload_asked", False)  # the button sits below the Store dropdown, so it asks for the next run
    repos = client.roadmap_repos(fresh=reload)
    stores = store_groups(repos)
    several = len(stores) > 1  # one store: no dropdown and the page is as it was
    home = {r["value"]: r.get("checkout") for r in repos}
    st.session_state["store_of"] = {r["value"]: r.get("checkout_name") for r in repos} if several else {}
    labels = {r["value"]: r["label"] for r in repos}
    if st.session_state.get("roadmap_repo") not in (None, *labels):  # the picked repo is no longer registered
        del st.session_state["roadmap_repo"]
    linked = st.query_params.get("repo")
    unknown = bool(linked) and linked not in labels
    default_repo = next((r["value"] for r in repos if r["default"]), next(iter(labels), None))
    if several:
        if st.session_state.get("roadmap_store") not in stores:
            wanted = linked if linked in labels else default_repo
            st.session_state["roadmap_store"] = home.get(wanted) or next(iter(stores))
        mine = st.session_state["roadmap_store"]
        named = st.query_params.get("store")
        if named and resolve_link(repos, named, linked)[1]:
            st.caption(f"The link named the store `{named}`, which does not hold `{linked}`; it is shown in its own store.")
        if st.session_state.get("roadmap_repo") and home[st.session_state["roadmap_repo"]] != mine:
            del st.session_state["roadmap_repo"]  # a repo of another store cannot stay picked
        firsts = {}
        for r in repos:
            firsts.setdefault(r.get("checkout"), r["value"])
        st.selectbox("Store", list(stores), format_func=stores.get, key="roadmap_store", on_change=pick_store, args=(firsts,))
        repos = [r for r in repos if r.get("checkout") == mine]
        labels = {r["value"]: r["label"] for r in repos}
    title, button = st.columns([4, 1], vertical_alignment="center")  # a widget's own label cannot hold a button
    with title:
        st.markdown("Repo")
    with button:
        st.button("\U0001F5C2\uFE0F", key="repo_reload", on_click=ask_reload,
                  help=f"Reload the list of repos registered with {store_name(client)}")
    default = next((i for i, r in enumerate(repos) if r["value"] == default_repo), 0)
    if linked and not unknown and linked in labels and "roadmap_repo" not in st.session_state:  # a fresh visit to a link; then the picker decides
        st.session_state["roadmap_repo"] = linked
    elif unknown or "roadmap_repo" in st.session_state:
        default = None if unknown and "roadmap_repo" not in st.session_state else 0
    picker, button = st.columns([4, 1], vertical_alignment="bottom")
    with picker:
        # once the key is in session state it decides the pick; passing an index too makes Streamlit warn
        pick = {} if "roadmap_repo" in st.session_state else {"index": default if labels else None}
        repo = st.selectbox("Repo", list(labels), format_func=labels.get, key="roadmap_repo", **pick,
                            placeholder="Pick a registered repo", label_visibility="collapsed") or ""
    with button:
        refresh = st.button("\U0001F504", key="roadmap_refresh", disabled=not repo,
                            help="Rebuild this repo's roadmap (writes openspec/roadmap.graph.yaml)")
    st.session_state["roadmap_view"] = current_view()  # the URL decides what is shown; the dropdown changes the URL
    waiting = 0
    if repo:
        try:
            waiting = client.decisions(repo)["pending"]
        except ApiError:
            pass  # the view itself says what is wrong
    names = {**VIEWS, "decisions": f"{VIEWS['decisions']} ({waiting})" if waiting else VIEWS["decisions"]}
    st.selectbox("View", list(names), format_func=names.get, key="roadmap_view", on_change=open_view, args=(repo,),
                 disabled=not repo)
    return repo, refresh


def content(client: ApiClient, repo: str, refresh: bool) -> Optional[str]:
    """The main area. Returns the change picked in it, if any."""
    save = st.session_state.pop("snapshot_asked", False)
    try:  # actions first, so what is read below is already up to date
        if refresh:
            client.refresh_roadmap(repo)
        if save:
            name = st.session_state.get("roadmap_snapshot_name", "").strip()
            st.success(f"Snapshot saved to {client.snapshot_roadmap(repo, name)['snapshot']}")
    except ApiError as e:
        st.error(e.message, title="The roadmap was not saved")

    if current_view() == "decisions":  # read from its own file, so it needs no roadmap
        st.query_params.update({**store_params(repo), "repo": repo, "view": "decisions"})
        show_decisions(client, repo)
        return None
    try:
        data = client.roadmap(repo)
    except ApiError as e:
        st.error(e.message, title="Cannot read the roadmap")
        return None
    if not data["generated"]:
        st.info("No roadmap yet. Click Refresh to generate it.")
        return None
    updated = datetime.fromisoformat(data["modified_at"]).astimezone().strftime("%Y-%m-%d %H:%M")
    st.caption(f"Updated {updated} | {data['path']}")
    view = current_view()
    st.query_params.update({**store_params(repo), "repo": repo, "view": view})
    if view == "specs":
        show_specs(client, repo, data["roadmap"])
    elif view == "changes":
        return show_changes(client, repo, data["roadmap"])
    else:
        show_milestones(data["roadmap"])
    return None


def render() -> None:
    client = get_client()
    if "repo" not in st.query_params and "console_place" in st.session_state:  # back from the other page, whose link names nothing
        st.query_params.update(st.session_state["console_place"])
    st.html(LINK_STYLE)
    try:
        with st.sidebar:
            repo, refresh = sidebar(client)
    except ApiError as e:
        st.error(e.message, title="Cannot list repos")
        return
    if not repo:
        linked = st.query_params.get("repo")
        if linked:
            st.info(f"`{linked}` is not a registered repo. Register it with `{store_name(client)} register <folder>`, or pick another.")
        else:
            st.info(f"No repo is registered. Run `{store_name(client)} register <folder>`.")
        return
    change = content(client, repo, refresh)
    if "repo" in st.query_params:
        st.session_state["console_place"] = st.query_params.to_dict()
    ticked = st.session_state.get("batch_ticked", {}) if current_view() == "changes" else {}
    with st.sidebar:
        show_chat(client, repo, change, ticked)
        snapshot_form(repo)


render()
