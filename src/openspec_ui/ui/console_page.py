"""Console page: a repo's milestones, its specs and changes with their documents, and a chat with the agent.

The repo controls, view links and chat are in the sidebar. Specs and Changes show a list beside the picked entry's documents.
Views and entries are links: the URL (`?repo=&view=&item=`) says what is shown, so it can be bookmarked. The change picked
in the Changes view is the one the chat is about.

Presentation only. Every state, count and total comes from the engine's payload (ApiClient); nothing is computed here.
"""

import os
from datetime import datetime
from typing import Any, Optional

import streamlit as st

from openspec_ui.ui.chat_panel import show_chat
from openspec_ui.ui.client import ApiClient, ApiError

STATE_TEXT = {
    "planned": "planned",
    "active": "in progress",
    "complete": "ready to archive (not done)",
    "archived": "done (archived)",
}
CHANGE_EMOJI = {"archived": "✅", "complete": "📦", "active": "🚧", "planned": "🗓️"}
SPEC_EMOJI = {"published": "✅", "modifying": "🚧", "draft": "📝"}
VIEWS = {"milestones": (":material/flag:", "Milestones"), "specs": (":material/description:", "Specs"),
         "changes": (":material/change_circle:", "Changes")}
CHANGE_TABS = ("proposal", "design", "tasks")
# Streamlit shades every link to the current page and cuts long labels off; these links all point here, so undo both.
# Only the picked one, marked by `selected()`, should stand out.
LINK_STYLE = """<style>
[data-testid="stPageLink"] a { background: transparent; }
[data-testid="stPageLink"] a:hover { text-decoration: underline; }
[data-testid="stPageLink"] a span, [data-testid="stPageLink"] a p {
    white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere; font-weight: 400; }
[data-testid="stPageLink"] a strong { font-weight: 700; }
</style>"""


def get_client() -> ApiClient:
    """The page's client. Tests seed `st.session_state['_client']`."""
    if "_client" not in st.session_state:
        st.session_state["_client"] = ApiClient(os.environ.get("OPENSPEC_UI_API_URL", "http://127.0.0.1:8000"))
    return st.session_state["_client"]


def selected(label: str) -> str:
    return f":primary[**{label}**]"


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
    params = {"repo": repo, "view": view} | ({"item": item} if item else {})
    st.page_link("console_page.py", label=label, query_params=params, **kwargs)


def pick(view: str, repo: str, entries: dict[str, str]) -> str:
    """The list pane: one link per entry; returns the name in the URL, or the first."""
    picked = st.query_params.get("item")
    if picked not in entries:
        picked = next(iter(entries))
    st.query_params["item"] = picked  # a click on a link to the same page does not update the address bar by itself
    with st.container(height=650, border=False, gap="xxsmall", key="roadmap_list"):
        for name, emoji in entries.items():
            link(f"{emoji} {selected(name) if name == picked else name}", repo, view, name)
    return picked


def show_documents(client: ApiClient, repo: str, kind: str, name: str) -> None:
    try:
        documents = client.roadmap_document(repo, kind, name)["documents"]
    except ApiError as e:
        st.error(e.message, title="Cannot read the documents")
        return
    found = {d["label"]: d for d in documents}
    # a change always offers proposal, design and tasks, so an unwritten one is visible as such
    labels = [*CHANGE_TABS, *(label for label in found if label not in CHANGE_TABS)] if kind == "change" else list(found)
    if not labels:
        st.caption("No documents.")
        return
    for tab, label in zip(st.tabs(labels, key=f"roadmap_tabs_{kind}_{name}"), labels):
        document = found.get(label)
        with tab:
            if document is None:
                st.caption("Not written yet.")
            elif document["text"] is None:
                st.warning(f"`{document['path']}` is no longer there. Click Refresh.")
            else:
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


def show_changes(client: ApiClient, repo: str, roadmap: dict[str, Any]) -> Optional[str]:
    """Returns the picked change."""
    changes = {c["change"]: c for c in roadmap["changes"]}
    if not changes:
        st.caption("No changes yet.")
        return None
    st.caption("  ".join(f"{CHANGE_EMOJI[state]} {text}" for state, text in STATE_TEXT.items()))
    left, right = st.columns([1, 4])
    with left:
        name = pick("changes", repo, {n: CHANGE_EMOJI.get(c["state"], "") for n, c in changes.items()})
    with right:
        change = changes[name]
        row = item_row(change)
        st.subheader(name)
        about = [row["State"], f"tasks {row['Tasks']}", change["milestone"] and f"milestone {change['milestone']}"]
        st.caption(" | ".join(a for a in about if a))
        if change["state"] == "planned":
            st.info("Planned in `milestones.yaml`; the change has not been created yet.")
        else:
            show_documents(client, repo, "change", name)
    return name


def current_view() -> str:
    view = st.query_params.get("view")
    return view if view in VIEWS else "milestones"


def sidebar(client: ApiClient) -> tuple[str, bool, bool, str]:
    """(repo, refresh clicked, snapshot clicked, snapshot name). The repo is '' until a registered one is chosen."""
    st.subheader("Console")
    title, button = st.columns([4, 1], vertical_alignment="center")  # a widget's own label cannot hold a button
    with title:
        st.markdown("Repo")
    with button:
        reload = st.button("\U0001F5C2\uFE0F", key="repo_reload", help="Reload the list of repos registered with graph-store")
    repos = client.roadmap_repos(fresh=reload)
    labels = {r["value"]: r["label"] for r in repos}
    default = next((i for i, r in enumerate(repos) if r["default"]), 0)
    if st.session_state.get("roadmap_repo") not in (None, *labels):  # the picked repo is no longer registered
        del st.session_state["roadmap_repo"]
    linked = st.query_params.get("repo")
    unknown = bool(linked) and linked not in labels
    if linked and not unknown and "roadmap_repo" not in st.session_state:  # a fresh visit to a link; then the picker decides
        st.session_state["roadmap_repo"] = linked
    elif unknown or "roadmap_repo" in st.session_state:
        default = None if unknown and "roadmap_repo" not in st.session_state else 0
    picker, button = st.columns([4, 1], vertical_alignment="bottom")
    with picker:
        repo = st.selectbox("Repo", list(labels), index=default if labels else None, format_func=labels.get, key="roadmap_repo",
                            placeholder="Pick a registered repo", label_visibility="collapsed") or ""
    with button:
        refresh = st.button("\U0001F504", key="roadmap_refresh", disabled=not repo,
                            help="Rebuild this repo's roadmap (writes openspec/roadmap.graph.yaml)")
    with st.form("snapshot", border=False):
        field, button = st.columns([4, 1], vertical_alignment="bottom")
        with field:
            name = st.text_input("Snapshot name", key="roadmap_snapshot_name", placeholder="mvp-1",
                                 help="Keeps a dated copy in openspec/roadmaps/. It is never overwritten.")
        with button:
            save = st.form_submit_button("\U0001F4F7", key="roadmap_snapshot", disabled=not repo, help="Snapshot")
    for view, (icon, label) in VIEWS.items():
        link(selected(label) if view == current_view() else label, repo, view, icon=icon)
    return repo, refresh, save, name.strip()


def content(client: ApiClient, repo: str, refresh: bool, save: bool, snapshot_name: str) -> Optional[str]:
    """The main area. Returns the change picked in it, if any."""
    try:  # actions first, so what is read below is already up to date
        if refresh:
            client.refresh_roadmap(repo)
        if save:
            st.success(f"Snapshot saved to {client.snapshot_roadmap(repo, snapshot_name)['snapshot']}")
    except ApiError as e:
        st.error(e.message, title="The roadmap was not saved")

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
    st.query_params.update({"repo": repo, "view": view})
    if view == "specs":
        show_specs(client, repo, data["roadmap"])
    elif view == "changes":
        return show_changes(client, repo, data["roadmap"])
    else:
        show_milestones(data["roadmap"])
    return None


def render() -> None:
    client = get_client()
    st.html(LINK_STYLE)
    try:
        with st.sidebar:
            repo, refresh, save, snapshot_name = sidebar(client)
    except ApiError as e:
        st.error(e.message, title="Cannot list repos")
        return
    if not repo:
        linked = st.query_params.get("repo")
        if linked:
            st.info(f"`{linked}` is not a registered repo. Register it with `graph-store register <folder>`, or pick another.")
        else:
            st.info("No repo is registered. Run `graph-store register <folder>`.")
        return
    change = content(client, repo, refresh, save, snapshot_name)
    with st.sidebar:
        show_chat(client, repo, change)


render()
