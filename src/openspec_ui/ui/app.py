"""Review console entry point: `openspec-ui ui` (or `streamlit run` on this file)."""

import streamlit as st

from openspec_ui.ui import views
from openspec_ui.ui.client import ApiError

st.set_page_config(page_title="openspec-ui review console", page_icon=":material/fact_check:", layout="wide")

client = views.get_client()
st.title("Review console")
st.caption("U (the agent) works; I (the human) decide at every checkpoint. OpenSpec keeps the record.")
views.show_flash()

try:
    runs = client.runs()
except ApiError as e:
    st.error(e.message, title="Cannot reach the engine")
    st.stop()

with st.sidebar:
    st.text_input("Reviewer name", key="reviewer", help="Recorded with each decision. Optional.")
    st.subheader("Runs")
    ids = [r["id"] for r in reversed(runs)]
    by_id = {r["id"]: r for r in runs}
    if ids:
        if st.session_state.get("selected_run") not in ids:
            st.session_state["selected_run"] = ids[0]
        st.selectbox("Run", ids, key="selected_run", format_func=lambda i: views.run_option_label(by_id[i]))
    else:
        st.caption("No runs yet.")
    with st.form("new_run"):
        name = st.text_input("Change name", key="new_change_name", placeholder="add-login-throttle", help="kebab-case, becomes the OpenSpec change name")
        intent = st.text_area("What should the agent do?", key="new_intent")
        started = st.form_submit_button("Start run", icon=":material/add:", key="start_run")
    if started:
        if not name.strip():
            st.error("Enter a change name.", title="Change name required")
        else:
            try:
                created = client.create_run(name.strip(), intent.strip() or None)
            except ApiError as e:
                st.error(e.message, title="Run was not created")
            else:
                st.session_state["selected_run"] = created["id"]
                views.flash("success", f"Run {created['change_name']} created. Continue it to start the agent.")
                st.rerun()

selected = st.session_state.get("selected_run")
if not selected:
    st.info("Start a run from the sidebar to begin.")
    st.stop()

views.render_run(client, selected, by_id[selected]["state"])
