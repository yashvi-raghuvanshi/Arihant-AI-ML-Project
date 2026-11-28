"""Chat panel shown beside every page: compact suggestions, fixed-height scrolling history, input pinned below it."""
import pandas as pd
import streamlit as st

from app.llm.suggested import SUGGESTED_QUESTIONS
from ui.lib import api
from ui.lib.fmt import tidy

CHAT_HEIGHT = 520

_SCROLL_JS = """<script>
setTimeout(function () {
  try {
    var root = window.parent.document.querySelector('.st-key-chat_scroll');
    if (!root) return;
    var els = [root].concat(Array.prototype.slice.call(root.querySelectorAll('*')));
    els.forEach(function (e) {
      var o = window.parent.getComputedStyle(e).overflowY;
      if ((o === 'auto' || o === 'scroll') && e.scrollHeight > e.clientHeight) { e.scrollTop = e.scrollHeight; }
    });
  } catch (err) {}
}, 150);
</script>"""


def _send(pid: str, question: str) -> None:
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state["chat"][-8:]]
    st.session_state["chat"].append({"role": "user", "content": question})
    try:
        res = api.chat(pid, question, history)
        msg = {"role": "assistant", "content": res["answer"], "evidence": res["evidence"],
               "tools_used": res["tools_used"], "validated": res["validated"], "source": res["source"]}
    except api.ApiFailure as exc:
        msg = {"role": "assistant", "content": f"Chat is unavailable right now: {exc.message}",
               "evidence": [], "tools_used": [], "validated": False, "source": "error"}
    st.session_state["chat"].append(msg)


def _scroll_to_latest() -> None:
    try:
        import streamlit.components.v1 as components
        components.html(_SCROLL_JS, height=0)
    except Exception:  # cosmetic only
        pass


def _pick_suggestion(key: str) -> None:
    """Pill callback: hand the chosen question to the normal pending-question flow, then clear the pill."""
    q = st.session_state.get(key)
    if q:
        st.session_state["pending_question"] = q
    st.session_state[key] = None


def _suggestions(pid: str, page: str) -> None:
    """Empty-state prompt chips; shown only until the first question is asked."""
    st.caption("Try asking")
    if hasattr(st, "pills"):
        key = f"sq_pills_{page}"
        st.pills("Suggested questions", SUGGESTED_QUESTIONS, selection_mode="single", key=key,
                 label_visibility="collapsed", on_change=_pick_suggestion, args=(key,))
    else:
        for i, q in enumerate(SUGGESTED_QUESTIONS):
            if st.button(q, key=f"sq_{page}_{i}", use_container_width=True, type="secondary"):
                st.session_state["pending_question"] = q
                st.rerun()


def render(pid: str, page: str) -> None:
    st.session_state.setdefault("chat", [])
    with st.container(key="chat_panel"):
        # fixed header, scrolling middle, pinned input: created in layout order, filled in logic order
        st.markdown('<div class="ap-chat-head"><div class="ap-chat-title">Ask about your portfolio</div>'
                    '<div class="ap-chat-sub">Uses only your calculated numbers. Not advice.</div></div>',
                    unsafe_allow_html=True)
        scroll = st.container(height=CHAT_HEIGHT, key="chat_scroll")
        footer = st.container(key="chat_input_slot")

        with footer:
            typed = st.chat_input("Ask a question", max_chars=400, key=f"chat_in_{page}")
        question = st.session_state.pop("pending_question", None) or typed
        if question and question.strip():
            _send(pid, question.strip())

        with scroll:
            if not st.session_state["chat"]:
                _suggestions(pid, page)
            for msg in st.session_state["chat"][-10:]:
                with st.chat_message(msg["role"]):
                    st.write(tidy(msg["content"]))
                    if msg["role"] == "assistant" and msg.get("evidence"):
                        with st.expander("Source numbers"):
                            df = pd.DataFrame(msg["evidence"])[["label", "value"]]
                            df["label"] = df["label"].map(tidy)
                            df["value"] = df["value"].astype(str).map(tidy)
                            st.dataframe(df, hide_index=True, use_container_width=True)
                            st.caption(f"Tools: {', '.join(msg['tools_used'])}")
        if st.session_state["chat"]:
            _scroll_to_latest()
