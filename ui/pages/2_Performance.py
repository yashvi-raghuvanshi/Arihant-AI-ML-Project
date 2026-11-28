import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st  # noqa: E402

from ui.lib import charts, chat_panel, page, theme  # noqa: E402
from ui.lib.fmt import pct, pts, tidy  # noqa: E402

page.setup("Performance")
pid = page.need_portfolio()
main, side = st.columns([2.7, 1], gap="large")

with main:
    st.markdown("# Returns versus <span class='ap-accent'>the market</span>", unsafe_allow_html=True)
    choice = st.radio("Compare with", ["NIFTY500", "NIFTY50", "CATEGORY"], horizontal=True,
                      format_func={"NIFTY500": "Nifty 500 TRI", "NIFTY50": "Nifty 50 TRI", "CATEGORY": "Fund category index"}.get)
    perf = page.safe(pid, "performance", choice)
    risk = page.safe(pid, "risk")

    if perf and perf["status"] == "ok":
        mine, bench = perf["portfolio"], perf["benchmark_result"]
        measure = "XIRR" if mine["kind"] == "xirr" else "Return (under 1 year)"
        c = st.columns(3)
        c[0].markdown(theme.metric_card(f"Your {measure}", pct(mine["value"]), f"as of {perf['as_of']}"), unsafe_allow_html=True)
        c[1].markdown(theme.metric_card("Benchmark", pct(bench.get("value")), "same cash flows"), unsafe_allow_html=True)
        c[2].markdown(theme.metric_card("Difference", pts(perf.get("excess")), "yours minus index"), unsafe_allow_html=True)
        for note in (mine.get("reason"), bench.get("reason")):
            if note:
                st.markdown(f'<div class="ap-note">{tidy(note)}</div>', unsafe_allow_html=True)
        cov = perf["coverage"]
        if cov["excluded"]:
            with st.expander(f"Not included in returns ({len(cov['excluded'])})"):
                for e in cov["excluded"]:
                    st.write(f"- **{tidy(e['name'])}**: {tidy(e['reason'])}")
        if perf.get("assets"):
            st.plotly_chart(charts.excess_bar(perf["assets"]), use_container_width=True)
    elif perf:
        st.info(perf.get("reason", "Returns are not available yet."))

    if risk and risk.get("status") == "ok":
        st.plotly_chart(charts.growth_chart(risk), use_container_width=True)
        st.caption(tidy(risk["label"]))

with side:
    chat_panel.render(pid, "perf")
theme.footer()
