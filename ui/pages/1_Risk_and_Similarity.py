import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from ui.lib import charts, chat_panel, page, theme  # noqa: E402
from ui.lib.fmt import num, pct, tidy  # noqa: E402

page.setup("Risk and similarity")
pid = page.need_portfolio()
main, side = st.columns([2.7, 1], gap="large")

with main:
    st.markdown("# Risk and <span class='ap-accent'>similarity</span>", unsafe_allow_html=True)
    conc, risk, simi, flags = (page.safe(pid, w) for w in ("concentration", "risk", "similarity", "flags"))

    if risk and risk["status"] == "ok":
        st.markdown(f'<div class="ap-note">{risk["label"]} As of {risk["as_of"]}.</div>', unsafe_allow_html=True)
        c = st.columns(4)
        c[0].markdown(theme.metric_card("Volatility", pct(risk["volatility"]), f"Nifty 500: {pct(risk['benchmark_volatility'])}"), unsafe_allow_html=True)
        c[1].markdown(theme.metric_card("Max drawdown", pct(risk["max_drawdown"]), f"now {pct(risk['current_drawdown'])}"), unsafe_allow_html=True)
        c[2].markdown(theme.metric_card("Beta (Nifty 500)", num(risk["beta"]), "market = 1.00"), unsafe_allow_html=True)
        c[3].markdown(theme.metric_card("Sharpe", num(risk["sharpe"]), f"risk free {pct(risk['risk_free_rate'])}"), unsafe_allow_html=True)
        cov = risk["coverage"]
        if cov["excluded"] or cov["included_share"] < 0.999:
            with st.expander(f"Coverage: {pct(cov['included_share'], 0)} of analysed value"):
                for e in cov["excluded"]:
                    st.write(f"- **{tidy(e['name'])}**: {tidy(e['reason'])}")
        for n in risk.get("notes", []):
            st.info(tidy(n))
        st.plotly_chart(charts.drawdown_chart(risk), use_container_width=True)
    elif risk:
        st.info(risk.get("reason", "Risk metrics are not available yet."))

    if conc and conc["sectors"]:
        l, r = st.columns(2)
        l.plotly_chart(charts.sector_bar(conc["sectors"]), use_container_width=True)
        r.plotly_chart(charts.holdings_treemap(conc["positions"]), use_container_width=True)
        cov = conc["coverage"]
        if cov.get("note"):
            st.markdown(f'<div class="ap-note">{cov["note"]}</div>', unsafe_allow_html=True)

    st.markdown("### Similar behaviour")
    if simi and simi.get("heatmap"):
        st.caption(tidy(simi["note"]))
        st.plotly_chart(charts.corr_heatmap(simi["heatmap"]), use_container_width=True)
        st.write(f"Average correlation (weighted): **{num(simi['avg_correlation'])}**")
    elif simi:
        st.info(simi.get("reason", "Not enough history for correlations."))

    st.markdown("### Flags")
    if flags and flags["flags"]:
        df = pd.DataFrame([{"Severity": f["severity"], "Rule": f["rule_id"],
                            "Observed": f"{f['observed']:.3g}" if isinstance(f["observed"], (int, float)) else "n/a",
                            "Threshold": f"{f['threshold']:.3g}", "Assets": tidy(", ".join(f["assets"]) or "portfolio")
                            } for f in flags["flags"]])
        st.dataframe(df, hide_index=True, use_container_width=True)
        pick = st.selectbox("Open a flag", range(len(flags["flags"])),
                            format_func=lambda i: f"{flags['flags'][i]['severity']}: {tidy(flags['flags'][i]['title'])}")
        f = flags["flags"][pick]
        st.markdown(f'<div class="ap-flag" style="border-left-color:{theme.SEVERITY_COLOR[f["severity"]]}">'
                    f'<div class="h">{theme.pill(f["severity"], theme.SEVERITY_COLOR[f["severity"]])}'
                    f'<span>{tidy(f["title"])}</span></div>'
                    f'<div class="d">{tidy(f["detail"])}</div></div>', unsafe_allow_html=True)
        page.ask_why(f, key="risk_why")
    elif flags:
        st.success("No risk flags are raised.")

with side:
    chat_panel.render(pid, "risk")
theme.footer()
