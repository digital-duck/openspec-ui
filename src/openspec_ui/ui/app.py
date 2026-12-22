"""Console entry point: `openspec-ui ui` (or `streamlit run` on this file). The Console is the one page."""

from pathlib import Path

import streamlit as st

HERE = Path(__file__).parent

st.set_page_config(page_title="openspec-ui console", page_icon=":material/terminal:", layout="wide")
st.navigation([
    st.Page(HERE / "console_page.py", title="Console", icon=":material/terminal:", default=True),
]).run()
