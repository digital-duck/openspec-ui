"""What the Console and the Chat Log pages share. Importing a page module would run it, so it lives here."""

import os

import streamlit as st

from openspec_ui.ui.client import ApiClient, ApiError

# Streamlit shades every link to the current page and cuts long labels off; these links all point here, so undo both.
# Only the picked one, marked by `selected()`, should stand out.
LINK_STYLE = """<style>
[data-testid="stPageLink"] a { background: transparent; }
[data-testid="stPageLink"] a:hover { text-decoration: underline; }
[data-testid="stPageLink"] a span, [data-testid="stPageLink"] a p {
    white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere; font-weight: 400; }
[data-testid="stPageLink"] a strong { font-weight: 700; }
/* four workflow buttons share one narrow row */
.st-key-actions button { padding-left: 0.2rem; padding-right: 0.2rem; }
.st-key-actions button p { white-space: nowrap; font-size: 0.85rem; }
/* Save exploration and Accept All share one narrow row */
.st-key-extras button { padding-left: 0.3rem; padding-right: 0.3rem; gap: 0; }
.st-key-extras button p, .st-key-extras label p { white-space: nowrap; font-size: 0.78rem; }
.st-key-extras label > div { min-width: 0; margin-right: 0; }
.st-key-extras button [data-testid="stIconMaterial"] { display: none; }  /* the popover's arrow: no room for it */
/* the three answers to a permission request share one row */
.st-key-answers button { padding-left: 0.2rem; padding-right: 0.2rem; }
.st-key-answers button p { white-space: nowrap; font-size: 0.8rem; }
/* main panel: side margins 30% narrower than Streamlit's 5rem (small screens keep its own 1rem) */
@media (min-width: 640px) {
  [data-testid="stMainBlockContainer"] { padding-left: 3.5rem; padding-right: 3.5rem; }
}
</style>"""


def get_client() -> ApiClient:
    """The page's client. Tests seed `st.session_state['_client']`.

    A client kept from before `client.py` was edited lacks the new methods, so it is replaced by one of the class now loaded."""
    from openspec_ui.ui.client import ApiClient as Current  # looked up now: Streamlit reloads edited modules

    kept = st.session_state.get("_client")
    if kept is None:
        st.session_state["_client"] = Current(os.environ.get("OPENSPEC_UI_API_URL", "http://127.0.0.1:8001"))
    elif not isinstance(kept, Current):  # a subclass of the loaded class is fine
        st.session_state["_client"] = Current(kept.base_url, http=kept._http)
    return st.session_state["_client"]


def selected(label: str) -> str:
    return f":primary[**{label}**]"


def store_name(client: ApiClient) -> str:
    """The store command's name for hint text, as the engine has it. The page makes up no rule: if it cannot ask, it says the default."""
    try:
        return client.roadmap_tool()["name"]
    except (ApiError, KeyError, TypeError):
        return "openspec-store"


def store_groups(repos: list[dict]) -> dict[str, str]:
    """The stores (checkouts) that hold the listed repos, in list order: {checkout path: folder name}. Grouped by path, not name."""
    found: dict[str, str] = {}
    for repo in repos:
        if repo.get("checkout"):
            found.setdefault(repo["checkout"], repo.get("checkout_name") or repo["checkout"])
    return found


def resolve_link(repos: list[dict], store: str | None, repo: str | None) -> tuple[str | None, bool]:
    """(the checkout of the repo a link names, whether the link named another store). The repo decides; the store is a hint.
    An unknown repo has no checkout."""
    mine = next((r for r in repos if r["value"] == repo), None)
    if not mine:
        return None, False
    return mine.get("checkout"), bool(store) and store != mine.get("checkout_name")


def store_params(repo: str) -> dict[str, str]:
    """The `store` part of a link to a repo: only when several stores are offered, so one store keeps today's addresses."""
    name = st.session_state.get("store_of", {}).get(repo)
    return {"store": name} if name else {}
