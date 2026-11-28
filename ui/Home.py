"""Overview page: journey (upload -> warnings -> overview -> flag -> ask why -> delete)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from ui.lib import api, charts, chat_panel, page, theme  # noqa: E402
from ui.lib.fmt import inr, num, pct, pts, tidy  # noqa: E402

page.setup("Overview")

def upload_view() -> None:
    st.markdown("# Understand your portfolio, <span class='ap-accent'>in minutes</span>", unsafe_allow_html=True)
    st.markdown("Upload your stock ledger or mutual fund CAS to analyze returns, risk, and concentration. "
                "Files are processed in memory and deleted immediately.")
    st.markdown("<style>"
                ".st-key-upload_card{box-sizing:border-box !important;width:100% !important;}"
                ".st-key-upload_card > div, .st-key-upload_card [data-testid='stElementContainer'],"
                ".st-key-upload_card [data-testid='stFileUploader'], .st-key-upload_card [data-testid='stFileUploaderDropzone'],"
                ".st-key-upload_card section{width:100% !important;max-width:100% !important;box-sizing:border-box !important;}"
                "</style>", unsafe_allow_html=True)
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        with st.container(key="upload_card"):
            st.markdown("#### Upload your files")
            csv = st.file_uploader("Stock ledger (CSV or Excel)", type=["csv", "xlsx"])
            cas = st.file_uploader("Mutual fund CAS (CAMS / KFintech PDF)", type=["pdf"])
            pw = st.text_input("CAS password", type="password", key="cas_pw") if cas else None
            go = st.button("Analyse portfolio", type="primary", disabled=not (csv or cas))
        if go:
            with st.spinner("Reading your files and loading market data..."):
                try:
                    res = api.create_portfolio(csv, cas, pw)
                except api.ApiFailure as exc:
                    st.error(exc.message)
                else:
                    st.cache_data.clear()
                    st.session_state.update(pid=res["portfolio_id"], upload_result=res, chat=[])
                    try:
                        del st.session_state["cas_pw"]
                    except KeyError:
                        pass
                    st.rerun()
    with right:
        st.markdown('<div class="ap-card"><h4 class="ap-accent">What you get</h4>'
                    '<ul><li>Health score out of 100 with a plain explanation for each part</li>'
                    '<li>Returns (XIRR) against Nifty 50 and Nifty 500 total return indexes</li>'
                    '<li>Concentration, risk and fund-similarity checks</li>'
                    '<li>A chat that answers only from your calculated numbers</li></ul></div>', unsafe_allow_html=True)



def overview(pid: str) -> None:
    summary, health, flags = page.safe(pid, "summary"), page.safe(pid, "health"), page.safe(pid, "flags")
    if summary is None:
        return
    st.markdown("# Your portfolio, <span class='ap-accent'>at a glance</span>", unsafe_allow_html=True)

    result = st.session_state.get("upload_result") or {}
    if result.get("warnings"):
        with st.expander(f"Warnings from your upload ({len(result['warnings'])})", expanded=True):
            for w in result["warnings"]:
                st.write(f"- {w}")

    c = st.columns(4)
    share = (summary["supported_value"] / summary["total_value"]) if summary["total_value"] else None
    cnt = summary["counts"]
    c[0].markdown(theme.metric_card("Portfolio value", inr(summary["total_value"]), f"as of {summary['as_of'] or 'n/a'}"), unsafe_allow_html=True)
    c[1].markdown(theme.metric_card("Value analysed", pct(share, 0), "supported assets"), unsafe_allow_html=True)
    c[2].markdown(theme.metric_card("Holdings", f"{cnt['stocks']} + {cnt['funds']}", "stocks + funds"), unsafe_allow_html=True)
    perf = summary["performance"]
    mine = (perf.get("portfolio") or {})
    label = "XIRR" if mine.get("kind") == "xirr" else "Return (under 1 year)"
    c[3].markdown(theme.metric_card(label, pct(mine.get("value")), f"vs Nifty 500 TRI {pts(perf.get('excess'))}" if perf.get("excess") is not None else "benchmark n/a"), unsafe_allow_html=True)

    st.markdown("&nbsp;")
    a, b = st.columns([1, 1.15], gap="large")
    with a:
        if health and health["total"] is not None:
            st.plotly_chart(charts.score_gauge(health["total"], health["band"]), use_container_width=True)
        else:
            st.info("The health score could not be computed yet. Check that market data and index files are loaded.")
    with b:
        if health and any(x["available"] for x in health["components"]):
            st.plotly_chart(charts.component_bars(health["components"]), use_container_width=True)
    if health and health.get("note"):
        st.markdown(f'<div class="ap-note">{health["note"]}</div>', unsafe_allow_html=True)
    if health:
        with st.expander("Why this score"):
            for comp in health["components"]:
                st.write(tidy(comp["explanation"]))

    d, e = st.columns([1, 1.15], gap="large")
    with d:
        st.plotly_chart(charts.asset_mix_donut(summary["holdings"]), use_container_width=True)
    with e:
        st.markdown("#### Top flags")
        if flags and flags["flags"]:
            for i, f in enumerate(flags["flags"][:3]):
                st.markdown(f'<div class="ap-flag" style="border-left-color:{theme.SEVERITY_COLOR[f["severity"]]}">'
                            f'<div class="h">{theme.pill(f["severity"], theme.SEVERITY_COLOR[f["severity"]])}'
                            f'<span>{tidy(f["title"])}</span></div>'
                            f'<div class="d">{tidy(f["detail"])}</div></div>', unsafe_allow_html=True)
                page.ask_why(f, key=f"ov_why_{i}")
        else:
            st.success("No risk flags are raised.")

    if summary["unsupported"]:
        st.markdown("#### Not part of the risk metrics")
        for u in summary["unsupported"]:
            st.markdown(f"- **{tidy(u['name'])}**: {tidy(u['reason'])}")

    with st.expander("Update files (a new upload replaces only that type)"):
        csv = st.file_uploader("Stock ledger", type=["csv", "xlsx"], key="upd_csv")
        cas = st.file_uploader("Fund CAS", type=["pdf"], key="upd_cas")
        pw = st.text_input("CAS password", type="password", key="upd_pw") if cas else None
        if st.button("Replace", disabled=not (csv or cas)):
            try:
                res = api.replace_files(pid, csv, cas, pw)
            except api.ApiFailure as exc:
                st.error(exc.message)
            else:
                st.cache_data.clear()
                st.session_state["upload_result"] = res
                st.rerun()

    st.markdown("#### Delete my data")
    sure = st.checkbox("I understand this removes this portfolio and everything calculated from it")
    if st.button("Delete portfolio", disabled=not sure):
        try:
            api.delete_portfolio(pid)
        except api.ApiFailure as exc:
            st.error(exc.message)
        else:
            st.cache_data.clear()
            for k in ("pid", "upload_result", "chat", "pending_question"):
                st.session_state.pop(k, None)
            st.rerun()


pid = st.session_state.get("pid")
if not pid:
    upload_view()
else:
    main, side = st.columns([2.7, 1], gap="large")
    with main:
        overview(pid)
    with side:
        chat_panel.render(pid, "home")
theme.footer()