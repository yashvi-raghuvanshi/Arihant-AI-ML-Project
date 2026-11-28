"""Plotly figures built from API payloads. Colours and font follow the Arihant Plus theme."""
import plotly.graph_objects as go

from ui.lib import theme
from ui.lib.fmt import tidy

_LAYOUT = dict(font=dict(family=theme.FONT, color=theme.BLACK, size=13), paper_bgcolor="rgba(0,0,0,0)",
               plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=10, r=10, t=36, b=10))
_UNKNOWN_BUCKETS = {"Diversified fund", "Unclassified", "Thematic fund (other)"}


def _base(fig: go.Figure, height: int, title: str | None = None) -> go.Figure:
    fig.update_layout(**_LAYOUT, height=height)
    if title:  # passing title=None makes plotly render the word "undefined"
        fig.update_layout(title=dict(text=title, font=dict(size=15, color=theme.BLACK)))
    return fig


def score_gauge(score: float, band: str) -> go.Figure:
    color = theme.BAND_COLOR.get(band, theme.PURPLE)
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=score, number=dict(font=dict(size=58, color=theme.BLACK)),
        title=dict(text=band, font=dict(size=18, color=color)),
        gauge=dict(axis=dict(range=[0, 100], tickcolor=theme.GREY, tickvals=[0, 50, 100], tickfont=dict(size=12)), bar=dict(color=color, thickness=0.28),
                   bgcolor="white", borderwidth=0,
                   steps=[dict(range=[0, 50], color="#F8DADA"), dict(range=[50, 75], color="#FBEFC9"),
                          dict(range=[75, 100], color="#DCEFE0")])))
    _base(fig, 280)
    fig.update_layout(margin=dict(l=40, r=40, t=50, b=10))
    return fig


def component_bars(components: list[dict]) -> go.Figure:
    names = [c["name"] for c in components][::-1]
    vals = [(c["score_100"] if c["available"] else 0) for c in components][::-1]
    text = [(f"{c['score_100']:.0f}/100" if c["available"] else "n/a") for c in components][::-1]
    colors = [(theme.PURPLE if c["available"] else "#CFCFCF") for c in components][::-1]
    fig = go.Figure(go.Bar(x=vals, y=names, orientation="h", text=text, textposition="outside",
                           textfont=dict(size=12), marker=dict(color=colors), cliponaxis=False))
    fig.update_xaxes(range=[0, 100], showgrid=False, visible=False)
    fig.update_yaxes(showgrid=False, automargin=True)
    _base(fig, 280, "Score by part")
    fig.update_layout(margin=dict(l=10, r=72, t=36, b=10))
    return fig


def asset_mix_donut(holdings: list[dict]) -> go.Figure:
    buckets = {"Stocks": 0.0, "Equity funds": 0.0, "Unsupported": 0.0}
    for h in holdings:
        v = h.get("value") or 0.0
        if h.get("supported") is False or h.get("value") is None:
            buckets["Unsupported"] += v
        elif h["kind"] == "STOCK":
            buckets["Stocks"] += v
        else:
            buckets["Equity funds"] += v
    fig = go.Figure(go.Pie(labels=list(buckets), values=list(buckets.values()), hole=0.64, sort=False, insidetextorientation="horizontal",
                           marker=dict(colors=[theme.PURPLE, theme.GREEN, theme.LIME_DEEP], line=dict(color="white", width=2)),
                           textinfo="percent", hovertemplate="%{label}: %{percent}<extra></extra>"))
    return _base(fig, 280, "Asset mix by value")


def sector_bar(sectors: list[dict], top: int = 12) -> go.Figure:
    rows = sectors[:top][::-1]
    fig = go.Figure(go.Bar(
        x=[r["weight"] * 100 for r in rows], y=[tidy(r["sector"]) for r in rows], orientation="h",
        marker=dict(color=[("#CFCFCF" if r["sector"] in _UNKNOWN_BUCKETS else theme.PURPLE) for r in rows]),
        text=[f"{r['weight'] * 100:.1f}%" for r in rows], textposition="outside", cliponaxis=False))
    fig.update_xaxes(title="Share of analysed value (%)", showgrid=False)
    fig.update_yaxes(automargin=True)
    return _base(fig, 380, "Sector exposure (grey = unclassified)")


def holdings_treemap(positions: list[dict]) -> go.Figure:
    ids, labels, parents, values = ["root"], ["Portfolio"], [""], [0]
    seen = set()
    for p in positions:
        sid = f"s:{p['sector']}"
        if sid not in seen:
            seen.add(sid)
            ids.append(sid), labels.append(tidy(p["sector"])), parents.append("root"), values.append(0)
        ids.append(f"h:{p['asset_id']}"), labels.append(tidy(p["name"])), parents.append(sid), values.append(p["value"])
    fig = go.Figure(go.Treemap(ids=ids, labels=labels, parents=parents, values=values, branchvalues="remainder",
                               marker=dict(colorscale=[[0, "#EBDDF7"], [1, theme.PURPLE]]),
                               textinfo="label+percent root", hovertemplate="%{label}<extra></extra>"))
    return _base(fig, 420, "Holdings by value")


def corr_heatmap(heat: dict) -> go.Figure:
    fig = go.Figure(go.Heatmap(
        z=heat["matrix"], x=[tidy(v) for v in heat["labels"]], y=[tidy(v) for v in heat["labels"]], zmin=-1, zmax=1,
        colorscale=[[0, theme.GREEN], [0.5, "#FFFFFF"], [1, theme.PURPLE]],
        text=[[("" if v is None else tidy(f"{v:.2f}")) for v in row] for row in heat["matrix"]],
        texttemplate="%{text}", hovertemplate="%{x} / %{y}: %{z:.2f}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    return _base(fig, 460, "Daily return correlation (last year)")


def drawdown_chart(risk: dict) -> go.Figure:
    d = risk["drawdown"]
    fig = go.Figure(go.Scatter(x=d["dates"], y=[v * 100 for v in d["values"]], mode="lines", fill="tozeroy",
                               line=dict(color=theme.RED, width=2), fillcolor="rgba(214,69,69,.16)"))
    fig.update_yaxes(title="Below peak (%)", showgrid=True, gridcolor="#EEE")
    return _base(fig, 320, "Drawdown (back-test)")


def growth_chart(risk: dict) -> go.Figure:
    bt = risk["backtest"]
    fig = go.Figure()
    style = {"portfolio": ("Your current mix", theme.PURPLE, 3, "solid"),
             "NIFTY500": ("Nifty 500 TRI", theme.BLACK, 2, "solid"),
             "NIFTY50": ("Nifty 50 TRI", theme.GREEN, 2, "dash")}
    for key, (name, color, width, dash) in style.items():
        if key in bt:
            fig.add_trace(go.Scatter(x=bt[key]["dates"], y=bt[key]["values"], name=name, mode="lines",
                                     line=dict(color=color, width=width, dash=dash)))
    fig.update_yaxes(title="Growth of 100", gridcolor="#EEE")
    fig.update_layout(legend=dict(orientation="h", y=1.12))
    return _base(fig, 380, "Growth of 100 (back-test)")


def excess_bar(assets: list[dict]) -> go.Figure:
    rows = [a for a in assets if a.get("excess") is not None][::-1]
    vals = [a["excess"] * 100 for a in rows]
    fig = go.Figure(go.Bar(x=vals, y=[tidy(a["name"]) for a in rows], orientation="h",
                           marker=dict(color=[(theme.GREEN if v >= 0 else theme.RED) for v in vals]),
                           text=[tidy(f"{v:+.1f} pts") for v in vals], textposition="outside", cliponaxis=False))
    fig.update_xaxes(title="Excess return vs benchmark (percentage points)", gridcolor="#EEE", zeroline=True)
    fig.update_yaxes(automargin=True)
    _base(fig, max(240, 60 + 46 * len(rows)), "Excess return per holding")
    fig.update_layout(margin=dict(l=10, r=70, t=36, b=10))
    return fig
