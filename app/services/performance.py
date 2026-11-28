"""DB glue for returns: loads holdings, transactions and index series, calls the pure functions
in analytics/returns.py, and caches the result in metrics_cache.

Included in XIRR: every holding (open or closed) that is supported and has complete history.
Unsupported assets and funds whose XIRR is unavailable are listed under coverage.excluded.
"""
from __future__ import annotations

from dataclasses import asdict

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.returns import (CashFlow, ReturnResult, benchmark_return, compute_return,
                                   excess_return, ledger_cashflows)
from app.config import get_config
from app.data.benchmarks import load_benchmark
from app.data.mapping import category_benchmark
from app.data.navs import category_short
from app.db import models as m
from app.db.cache import cached_metric

BENCHMARK_CHOICES = ("NIFTY50", "NIFTY500", "CATEGORY")


def _index_for(asset: m.Asset, benchmark: str) -> str:
    if benchmark == "CATEGORY":
        if asset.kind == "MF":
            return category_benchmark(category_short(asset.category))
        return str(get_config()["default_benchmark"]).upper()
    return benchmark


def get_performance(session: Session, portfolio_id: str, benchmark: str = "NIFTY500") -> dict:
    benchmark = benchmark.upper()
    if benchmark not in BENCHMARK_CHOICES:
        raise ValueError(f"benchmark must be one of {', '.join(BENCHMARK_CHOICES)}")
    rows = session.execute(select(m.Holding, m.Asset).join(m.Asset, m.Asset.asset_id == m.Holding.asset_id)
                           .where(m.Holding.portfolio_id == portfolio_id)).all()
    index_names = sorted({_index_for(a, benchmark) for _, a in rows})
    tri = {name: load_benchmark(session, name) for name in index_names}
    params = {"benchmark": benchmark,
              "index_ends": {n: (str(s.index[-1]) if len(s) else None) for n, s in tri.items()}}
    return cached_metric(session, portfolio_id, "performance", params,
                         lambda: _compute(session, portfolio_id, benchmark, rows, tri))


def _dump(r: ReturnResult) -> dict:
    return asdict(r)


def _compute(session: Session, portfolio_id: str, benchmark: str, rows, tri: dict[str, pd.Series]) -> dict:
    portfolio = session.get(m.Portfolio, portfolio_id)
    as_of = portfolio.as_of_date
    if as_of is None:
        return {"status": "unavailable", "reason": "Market data has not been loaded yet.",
                "benchmark": benchmark, "as_of": None}

    included, excluded = [], []
    for h, a in rows:
        label = a.name or a.ticker or a.asset_id
        if h.supported is False:
            excluded.append({"name": label, "reason": h.reason or "Unsupported asset."})
        elif h.xirr_available is False:
            excluded.append({"name": label, "reason": h.xirr_reason or "XIRR unavailable for this asset."})
        elif h.quantity > 0 and h.value is None:
            excluded.append({"name": label, "reason": "No market value available."})
        else:
            included.append((h, a))

    txns = session.execute(select(m.Transaction).where(m.Transaction.portfolio_id == portfolio_id)).scalars().all()
    by_asset: dict[str, list] = {}
    for t in txns:
        by_asset.setdefault(t.asset_id, []).append(t)

    flows_by_asset: dict[str, list[CashFlow]] = {}
    value_by_asset: dict[str, float] = {}
    for h, a in included:
        flows_by_asset[a.asset_id] = ledger_cashflows(by_asset.get(a.asset_id, []))
        value_by_asset[a.asset_id] = float(h.value or 0.0)
    flows_by_asset = {k: v for k, v in flows_by_asset.items() if v}

    total_value = sum(float(h.value or 0.0) for h, _ in rows)
    included_value = sum(value_by_asset.values())
    coverage = {"included_value": round(included_value, 2), "total_value": round(total_value, 2),
                "included_share": round(included_value / total_value, 4) if total_value else None,
                "excluded": excluded}
    out = {"status": "ok", "benchmark": benchmark, "as_of": as_of.isoformat(), "coverage": coverage}
    if not flows_by_asset:
        out.update(status="unavailable", reason="No supported assets with a transaction history.")
        return out

    asset_by_id = {a.asset_id: a for _, a in included}
    all_flows = [f for fl in flows_by_asset.values() for f in fl]
    yours = compute_return(all_flows, included_value, as_of)
    bench = benchmark_return(flows_by_asset, {aid: tri[_index_for(asset_by_id[aid], benchmark)]
                                              for aid in flows_by_asset}, as_of)
    out["portfolio"] = _dump(yours)
    out["benchmark_result"] = _dump(bench)
    out["excess"] = excess_return(yours, bench)

    per_asset = []
    for aid, flows in flows_by_asset.items():
        a = asset_by_id[aid]
        own = compute_return(flows, value_by_asset[aid], as_of)
        b = benchmark_return({aid: flows}, {aid: tri[_index_for(a, benchmark)]}, as_of)
        per_asset.append({"asset_id": aid, "name": a.name or a.ticker or aid, "kind": a.kind,
                          "index": _index_for(a, benchmark), "yours": _dump(own),
                          "benchmark_result": _dump(b), "excess": excess_return(own, b)})
    out["assets"] = per_asset
    return out
