"""Settings page: how the app runs the agent, what is in force and where it comes from, and which agents are installed.

Presentation only: the choices offered, every rule and every refusal come from the engine (ApiClient). A choice applies from the
next turn; a running turn is not changed.
"""

from typing import Any, Optional

import streamlit as st

from openspec_ui.ui.client import ApiClient, ApiError
from openspec_ui.ui.shared import LINK_STYLE, get_client

DEFAULT = "Default"
SOURCE = {"app": "your choice on this page", "environment": "the engine's environment", "default": "the default"}
NAMES = {"runner": "Runner", "model": "Model", "effort": "Effort", "max_turns": "Turns at once"}
UNSET = {"model": "not set, Claude Code decides", "effort": "not set, Claude Code decides"}


def shown(key: str, value: Any, runners: dict[str, str]) -> str:
    if value is None:
        return UNSET.get(key, "-")
    return runners.get(value, str(value)) if key == "runner" else str(value)


def in_force(values: dict[str, Any], choices: dict[str, Any]) -> None:
    runners = {r["id"]: r["label"] for r in choices["runner"]}
    st.dataframe([{"Setting": NAMES[k], "In force": shown(k, values[k]["value"], runners), "From": SOURCE[values[k]["source"]]}
                  for k in NAMES], hide_index=True, alt="What the next turn uses and where each value comes from")


def picker(label: str, key: str, options: list[Any], current: Optional[Any], format_func=str, help: Optional[str] = None) -> Any:
    """A selectbox with Default first; the engine's own choice is preselected. Returns None for Default."""
    st.session_state.setdefault(key, current if current in options else DEFAULT)
    picked = st.selectbox(label, [DEFAULT, *options], key=key, help=help,
                          format_func=lambda o: o if o == DEFAULT else format_func(o))
    return None if picked == DEFAULT else picked


def form(client: ApiClient, data: dict[str, Any]) -> None:
    choices, values = data["choices"], data["values"]
    chosen = {k: v["value"] if v["source"] == "app" else None for k, v in values.items()}
    runner_ids = [r["id"] for r in choices["runner"]]
    labels = {r["id"]: r["label"] + ("" if r["available"] else " (not installed)") for r in choices["runner"]}
    st.selectbox("Coding agent", ["Claude Code"], key="settings_agent", help="Only agents the Console can run with permission "
                 "requests reaching you can be picked.")
    with st.form("settings_form", border=True):
        runner = picker("Runner", "settings_runner", runner_ids, chosen["runner"], labels.get,
                        "claude -p, or the Claude Agent SDK (needs `pip install 'openspec-console[sdk]'`).")
        model = picker("Model", "settings_model", choices["model"], chosen["model"],
                       help="Claude Code's names. Add others under `models:` in the settings file.")
        effort = picker("Effort", "settings_effort", choices["effort"], chosen["effort"])
        limit = choices["max_turns"]
        turns = picker("Turns at once", "settings_max_turns", list(range(limit["min"], limit["max"] + 1)), chosen["max_turns"],
                       help="Most agent turns running at once across all repos.")
        saved = st.form_submit_button("Save", type="primary")
    st.caption("A choice applies from the next turn; a running turn is not changed. Default removes your choice.")
    if saved:
        try:
            client.save_settings(runner=runner, model=model, effort=effort, max_turns=turns)
            st.session_state["settings_saved"] = True
        except ApiError as e:
            st.session_state["settings_error"] = e.message
        st.rerun()


def agents_table(agents: list[dict[str, Any]]) -> None:
    st.dataframe([{"Agent": a["name"], "Installed": "yes" if a["installed"] else "no", "Version": a["version"] or "-",
                   "Supported": "yes" if a["supported"] else "not supported yet"} for a in agents],
                 hide_index=True, alt="Known coding agents")


def store_table(store: dict[str, Any]) -> None:
    st.subheader("Repo store")
    st.dataframe([{"Command": store["command"], "Version": store["version"] or "-",
                   "Checkout": ", ".join(store["store_dirs"]) or "the command's own"}], hide_index=True, alt="The repo store command in force")
    st.caption("Set `OPENSPEC_UI_STORE_COMMAND` and `OPENSPEC_UI_STORE_DIR` in the shell that runs the engine, then restart it. "
               "The older `OPENSPEC_UI_GRAPH_STORE` still works for the command.")


def render() -> None:
    client = get_client()
    st.html(LINK_STYLE)
    st.title("Settings")
    st.caption("How the app runs the agent. Permission requests and questions still wait for you; nothing here changes that.")
    try:
        data = client.settings()
    except ApiError as e:
        st.error(e.message, title="Cannot read the settings")
        return
    if st.session_state.pop("settings_saved", False):
        st.success("Saved. It applies from the next turn.")
    if message := st.session_state.pop("settings_error", None):
        st.error(message, title="Not saved")
    if data["error"]:
        st.error(data["error"], title="The settings file cannot be used")
        st.caption("No turn starts until it is fixed. The file is left as it is.")
        return
    st.subheader("In force")
    in_force(data["values"], data["choices"])
    sign_in = data["sign_in"]
    if sign_in["ok"]:
        st.caption("Claude Code is signed in.")
    else:
        st.warning(sign_in["problem"])
    st.subheader("Choose")
    form(client, data)
    st.caption(f"Settings file: `{data['file']}`. You may edit it too; extra model names go under `models:`.")
    st.subheader("Coding agents")
    agents_table(data["agents"])
    store_table(data["store"])


render()
