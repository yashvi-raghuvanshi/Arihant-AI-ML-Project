"""DB glue for Phase 5: positions, concentration, risk, similarity. Heavy maths lives in analytics/.

Weights are over SUPPORTED value (equity stocks and equity funds with a market value). Unsupported
assets (debt, hybrid, ETFs, unknown symbols) are shown by value but excluded from risk metrics, and
the coverage block says how much value that is.

Core numbers (value, weights, XIRR, concentration) are computed at upload; volatility, drawdown,
beta and correlation are computed on first request, then cached in metrics_cache.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics import concentration as conc
from app.analytics import risk as rk
from app.analytics import similarity as sim
from app.config import get_config
from app.data.benchmarks import load_benchmark
from app.data.navs import fund_group
from app.data.prices import load_prices
from app.db import models as m
from app.db.cache import cached_metric
from app.services.performance import get_performance

BACKTEST_LABEL = "Back-test: current mix held constant over the last year; not your actual history."


@dataclass
class Position:
    asset_id: str
    name: str
    kind: str            # STOCK / MF
    value: float
    weight: float        # share of supported value
    sector: str
    category: str | None
    k: int               # HHI divisor: 30 diversified funds, 1 thematic funds and stocks


@dataclass
class Universe:
    positions: list[Position] = field(default_factory=list)
    unsupported: list[dict] = field(default_factory=list)
    total_value: float = 0.0
    supported_value: float = 0.0
    as_of: object = None


def _name(a: m.Asset) -> str:
    return a.name or a.ticker or a.asset_id


def load_universe(session: Session, portfolio_id: str) -> Universe:
    cfg = get_config()
    kw, hh = cfg["fund_sector_keywords"], cfg["hhi"]
    portfolio = session.get(m.Portfolio, portfolio_id)
    rows = session.execute(select(m.Holding, m.Asset).join(m.Asset, m.Asset.asset_id == m.Holding.asset_id)
                           .where(m.Holding.portfolio_id == portfolio_id, m.Holding.quantity > 0)).all()
    uni = Universe(as_of=portfolio.as_of_date if portfolio else None)
    raw = []
    for h, a in rows:
        if h.value is None:
            uni.unsupported.append({"asset_id": a.asset_id, "name": _name(a), "kind": a.kind, "value": 0.0,
                                    "reason": h.reason or "No market value available."})
        elif h.supported is False:
            uni.total_value += h.value
            uni.unsupported.append({"asset_id": a.asset_id, "name": _name(a), "kind": a.kind, "value": h.value,
                                    "reason": h.reason or "Unsupported asset."})
        else:
            uni.total_value += h.value
            uni.supported_value += h.value
            raw.append((h, a))
    for h, a in raw:
        if a.kind == "STOCK":
            sector, k = a.sector or conc.UNCLASSIFIED, 1
        elif fund_group(a.category) == "thematic":
            sector, k = conc.fund_sector(_name(a), kw), hh["thematic_fund_k"]
        else:
            sector, k = conc.DIVERSIFIED_FUND, hh["diversified_fund_k"]
        uni.positions.append(Position(a.asset_id, _name(a), a.kind, h.value,
                                      h.value / uni.supported_value if uni.supported_value else 0.0,
                                      sector, a.category, k))
    uni.positions.sort(key=lambda p: -p.value)
    return uni


def holdings_out(session: Session, portfolio_id: str) -> list[dict]:
    """Every open holding with its value, weight (of total value) and support status."""
    rows = session.execute(select(m.Holding, m.Asset).join(m.Asset, m.Asset.asset_id == m.Holding.asset_id)
                           .where(m.Holding.portfolio_id == portfolio_id, m.Holding.quantity > 0)).all()
    total = sum(h.value or 0.0 for h, _ in rows)
    out = [{"asset_id": a.asset_id, "name": _name(a), "kind": a.kind, "quantity": h.quantity, "value": h.value,
            "weight": (h.value / total) if (total and h.value is not None) else None,
            "supported": h.supported, "reason": h.reason} for h, a in rows]
    return sorted(out, key=lambda r: -(r["value"] or 0.0))


# ------------------------------------------------------------------ concentration

def get_concentration(session: Session, portfolio_id: str) -> dict:
    uni = load_universe(session, portfolio_id)
    return cached_metric(session, portfolio_id, "concentration", {"value": round(uni.total_value, 2)},
                         lambda: _concentration(uni))


def _concentration(uni: Universe) -> dict:
    stocks = [p for p in uni.positions if p.kind == "STOCK"]
    funds = [p for p in uni.positions if p.kind == "MF"]
    h = conc.hhi([p.weight for p in stocks], [(p.weight, p.k) for p in funds])
    eff = conc.effective_holdings(h)
    members: dict[str, list[str]] = {}
    for p in uni.positions:
        members.setdefault(p.sector, []).append(p.name)
    breakdown = conc.sector_breakdown((p.sector, p.weight) for p in uni.positions)
    big = max(stocks, key=lambda p: p.weight, default=None)
    sec = conc.largest_known_sector(breakdown)
    unclassified_value = sum(p.value for p in stocks if p.sector == conc.UNCLASSIFIED)
    unsupported_value = uni.total_value - uni.supported_value
    return {
        "as_of": str(uni.as_of) if uni.as_of else None,
        "hhi": h, "effective_holdings": eff,
        "largest_stock": {"name": big.name, "weight": big.weight} if big else None,
        "largest_sector": {"name": sec[0], "weight": sec[1]} if sec else None,
        "sectors": [{"sector": s, "weight": w, "members": members[s]} for s, w in breakdown],
        "positions": [{"asset_id": p.asset_id, "name": p.name, "kind": p.kind, "value": p.value,
                       "weight": p.weight, "sector": p.sector, "category": p.category} for p in uni.positions],
        "top_holdings": [{"name": p.name, "weight": p.weight, "value": p.value} for p in uni.positions[:10]],
        "coverage": {"total_value": uni.total_value, "supported_value": uni.supported_value,
                     "unsupported_value": unsupported_value, "unclassified_value": unclassified_value,
                     "unsupported": uni.unsupported,
                     "note": ("Unsupported assets are shown by value but excluded from risk metrics."
                              if uni.unsupported else None)},
    }


# ---------------------------------------------------------------- return matrix

@dataclass
class ReturnData:
    matrix: pd.DataFrame
    weights: dict[str, float]
    names: dict[str, str]
    excluded: list[dict]
    included_share: float


def _return_data(session: Session, portfolio: m.Portfolio, uni: Universe) -> ReturnData | None:
    if portfolio.as_of_date is None or not uni.positions:
        return None
    mkt = get_config()["market"]
    prices, excluded = {}, []
    for p in uni.positions:
        df = load_prices(session, p.asset_id)
        if df.empty:
            excluded.append({"name": p.name, "reason": "No price history available."})
            continue
        col = (df["adj_close"].fillna(df["close"]) if p.kind == "STOCK" else df["close"])
        prices[p.asset_id] = pd.Series(col.to_numpy(), index=df["date"])
    matrix, short = rk.build_return_matrix(prices, portfolio.as_of_date, 365, mkt["min_trading_days"])
    by_id = {p.asset_id: p for p in uni.positions}
    excluded += [{"name": by_id[a].name, "reason": why} for a, why in short.items()]
    inc = {a: by_id[a].weight for a in matrix.columns}
    total = sum(inc.values())
    return ReturnData(matrix, {a: w / total for a, w in inc.items()} if total else {},
                      {a: by_id[a].name for a in matrix.columns}, excluded, total)


def _index_ends(session: Session, names=("NIFTY500", "NIFTY50")) -> dict:
    out = {}
    for n in names:
        s = load_benchmark(session, n)
        out[n] = str(s.index[-1]) if len(s) else None
    return out


def _series_payload(s: pd.Series) -> dict:
    return {"dates": [d.strftime("%Y-%m-%d") for d in s.index], "values": [round(float(v), 6) for v in s.to_numpy()]}


# ------------------------------------------------------------------------- risk

def get_risk(session: Session, portfolio_id: str) -> dict:
    uni = load_universe(session, portfolio_id)
    portfolio = session.get(m.Portfolio, portfolio_id)
    params = {"value": round(uni.total_value, 2), "index_ends": _index_ends(session)}
    return cached_metric(session, portfolio_id, "risk", params, lambda: _risk(session, portfolio, uni))


def _risk(session: Session, portfolio: m.Portfolio, uni: Universe) -> dict:
    rd = _return_data(session, portfolio, uni)
    base = {"as_of": str(portfolio.as_of_date) if portfolio.as_of_date else None, "label": BACKTEST_LABEL}
    if rd is None or rd.matrix.empty:
        reason = ("Market data has not been loaded yet." if rd is None else
                  "No supported asset has enough price history (126 trading days) for risk metrics.")
        return {**base, "status": "unavailable", "reason": reason,
                "coverage": {"included_share": 0.0, "excluded": rd.excluded if rd else []}}
    mkt = get_config()["market"]
    port = rk.portfolio_daily_returns(rd.matrix, rd.weights)
    out = {**base, "status": "ok", "days": len(port),
           "volatility": rk.volatility(port), "max_drawdown": rk.max_drawdown(port),
           "current_drawdown": rk.current_drawdown(port), "annualised_return": rk.annualised_return(port),
           "sharpe": rk.sharpe(port, mkt["risk_free_rate"]),
           "risk_free_rate": mkt["risk_free_rate"],
           "beta": None, "vol_ratio": None, "dd_ratio": None, "benchmark_volatility": None,
           "benchmark_max_drawdown": None, "notes": [],
           "coverage": {"included_share": rd.included_share, "excluded": rd.excluded,
                        "included": list(rd.names.values())},
           "drawdown": _series_payload(rk.drawdown_series(port)),
           "backtest": {"portfolio": _series_payload(rk.growth_of_100(port))}}
    for name in ("NIFTY500", "NIFTY50"):
        tri = load_benchmark(session, name)
        if len(tri) == 0:
            if name == "NIFTY500":
                out["notes"].append("Nifty 500 TRI is not loaded, so ratios and beta are unavailable.")
            continue
        br = rk.to_returns(tri)
        window = br[(br.index >= port.index[0]) & (br.index <= port.index[-1])]
        out["backtest"][name] = _series_payload(rk.growth_of_100(window))
        if name == "NIFTY500":
            out.update({k: v for k, v in rk.risk_ratios(port, window).items() if k != "common_days"})
            common = window[window.index.isin(port.index)]
            out["benchmark_volatility"] = rk.volatility(common)
            out["benchmark_max_drawdown"] = rk.max_drawdown(common)
    return out


# ------------------------------------------------------------------- similarity

def get_similarity(session: Session, portfolio_id: str) -> dict:
    uni = load_universe(session, portfolio_id)
    portfolio = session.get(m.Portfolio, portfolio_id)
    return cached_metric(session, portfolio_id, "similarity", {"value": round(uni.total_value, 2)},
                         lambda: _similarity(session, portfolio, uni))


def _similarity(session: Session, portfolio: m.Portfolio, uni: Universe) -> dict:
    cfg = get_config()["risk_flags"]
    rd = _return_data(session, portfolio, uni)
    names = {p.asset_id: p.name for p in uni.positions}
    funds = [p for p in uni.positions if p.kind == "MF"]
    corr = sim.correlation_matrix(rd.matrix) if rd is not None else pd.DataFrame()
    out = {"status": "ok" if not corr.empty else "unavailable",
           "note": "Fund similarity uses category and return correlation, not underlying holdings.",
           "avg_correlation": None, "similar_pairs": [], "similar_share": None, "comovement_pairs": [],
           "heatmap": None}
    if corr.empty:
        out["reason"] = "Not enough price history for correlations."
    else:
        out["avg_correlation"] = sim.weighted_avg_correlation(corr, rd.weights)
        out["heatmap"] = {"ids": list(corr.columns), "labels": [names[c] for c in corr.columns],
                          "matrix": [[None if pd.isna(v) else round(float(v), 4) for v in row]
                                     for row in corr.to_numpy()]}
        stock_w = {p.asset_id: p.weight for p in uni.positions if p.kind == "STOCK"}
        out["comovement_pairs"] = [
            {**p, "a_name": names[p["a"]], "b_name": names[p["b"]]}
            for p in sim.comovement_pairs(corr, stock_w, cfg["hidden_comovement"]["min_weight"],
                                          cfg["hidden_comovement"]["min_corr"])]
    if funds:   # category rule needs no returns, so it applies even without history
        pairs = sim.similar_fund_pairs([f.asset_id for f in funds], {f.asset_id: f.category for f in funds},
                                       corr, cfg["similar_fund_corr"])
        out["similar_pairs"] = [{**p, "a_name": names[p["a"]], "b_name": names[p["b"]]} for p in pairs]
        out["similar_share"] = sim.similar_share(pairs, {f.asset_id: f.value for f in funds})
    return out


# ---------------------------------------------------------------------- summary

def get_summary(session: Session, portfolio_id: str) -> dict:
    portfolio = session.get(m.Portfolio, portfolio_id)
    uni = load_universe(session, portfolio_id)
    holdings = holdings_out(session, portfolio_id)
    perf = get_performance(session, portfolio_id, "NIFTY500")
    return {
        "portfolio_id": portfolio_id,
        "as_of": str(portfolio.as_of_date) if portfolio.as_of_date else None,
        "total_value": round(uni.total_value, 2), "supported_value": round(uni.supported_value, 2),
        "counts": {"stocks": sum(1 for h in holdings if h["kind"] == "STOCK"),
                   "funds": sum(1 for h in holdings if h["kind"] == "MF"),
                   "unsupported": len(uni.unsupported)},
        "holdings": holdings, "unsupported": uni.unsupported,
        "performance": {"status": perf.get("status"), "portfolio": perf.get("portfolio"),
                        "benchmark": perf.get("benchmark_result"), "excess": perf.get("excess"),
                        "reason": perf.get("reason"), "coverage": perf.get("coverage")},
    }


def get_top_holdings(session: Session, portfolio_id: str, n: int = 5) -> list[dict]:
    n = max(1, min(10, int(n)))
    return get_concentration(session, portfolio_id)["top_holdings"][:n]
