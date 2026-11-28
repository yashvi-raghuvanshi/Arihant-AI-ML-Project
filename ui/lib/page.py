"""Shared page scaffolding: config, theme, cached API reads, flag 'ask why' hand-off."""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.lib import api, theme  # noqa: E402


def setup(title: str) -> None:
    st.set_page_config(page_title=f"{title} | Arihant Plus", layout="wide", initial_sidebar_state="collapsed")
    theme.apply_theme()
    theme.top_nav()


@st.cache_data(ttl=60, show_spinner=False)
def fetch(pid: str, what: str, benchmark: str | None = None):
    return api.get(pid, what, **({"benchmark": benchmark} if benchmark else {}))


def safe(pid: str, what: str, benchmark: str | None = None):
    try:
        return fetch(pid, what, benchmark)
    except api.ApiFailure as exc:
        st.error(exc.message)
        return None


def need_portfolio() -> str:
    pid = st.session_state.get("pid")
    if not pid:
        st.info("Upload your files on the Overview page first.")
        st.stop()
    return pid


def ask_why(flag: dict, key: str) -> None:
    if st.button("Ask why", key=key, type="secondary"):
        st.session_state["pending_question"] = f"Explain the flag: {flag['title']}"
        st.rerun()
