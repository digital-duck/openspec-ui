"""Console entry point: `openspec-console ui` (or `streamlit run` on this file). Three pages: the Console, the Chat Log and Settings."""

from pathlib import Path

import streamlit as st

HERE = Path(__file__).parent

st.set_page_config(page_title="OpenSpec Console", page_icon=":material/terminal:", layout="wide")
st.navigation([
    st.Page(HERE / "console_page.py", title="OpenSpec Console", icon=":material/terminal:", default=True),
    st.Page(HERE / "chat_log_page.py", title="Chat Log", icon=":material/history:"),
    st.Page(HERE / "settings_page.py", title="Settings", icon=":material/settings:"),
], position="sidebar").run()
