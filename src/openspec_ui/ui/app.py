"""Console entry point: `openspec-ui ui` (or `streamlit run` on this file). Routes between the pages."""

from pathlib import Path

import streamlit as st

HERE = Path(__file__).parent

st.set_page_config(page_title="openspec-ui review console", page_icon=":material/fact_check:", layout="wide")
st.navigation([
    st.Page(HERE / "console_page.py", title="Review console", icon=":material/fact_check:", default=True),
    st.Page(HERE / "roadmap_page.py", title="Roadmap", icon=":material/flag:", url_path="roadmap"),
]).run()
