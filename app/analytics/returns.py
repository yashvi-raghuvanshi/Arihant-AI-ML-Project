"""Returns: XIRR, CAGR, absolute return, and the fair benchmark XIRR. Pure functions, no I/O.

Sign convention: buys are negative, sells and dividends positive; current value is the last
(positive) flow. Day count is actual/365, as in Excel's XIRR.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Sequence

import pandas as pd
from scipy.optimize import brentq

# Searched left to right for the first sign change of NPV(r); the bracket then goes to brentq.
_GRID = (-0.999999, -0.99, -0.9, -0.5, -0.2, 0.0, 0.1, 0.25, 0.5, 1.0, 3.0, 10.0, 100.0, 1000.0)
MIN_DAYS_FOR_XIRR = 365


@dataclass(frozen=True)
class CashFlow:
    date: date
    amount: float


@dataclass
class ReturnResult:
    kind: str                       # 'xirr' | 'absolute' | 'unavailable'
    value: float | None = None      # decimal, e.g. 0.123 = 12.3%
    reason: str | None = None       # why unavailable, or a note
    start_date: date | None = None
    as_of: date | None = None
    days: int | None = None


# ------------------------------------------------------------------ basic maths

def xirr(flows: Sequence[tuple[date, float] | CashFlow]) -> float | None:
    """Solve sum(CF_i / (1+r)^((d_i - d_0)/365)) = 0 with brentq. None if there is no sign
    change (all inflows or all outflows) or no root is bracketed."""
    pts = sorted(((f.date, f.amount) if isinstance(f, CashFlow) else f for f in flows), key=lambda t: t[0])
    pts = [(d, float(a)) for d, a in pts if a]
    if len(pts) < 2 or not (any(a < 0 for _, a in pts) and any(a > 0 for _, a in pts)):
        return None
    d0 = pts[0][0]
    ts = [((d - d0).days / 365.0, a) for d, a in pts]
    if all(t == 0 for t, _ in ts):
        return None

    def npv(r: float) -> float:
        return sum(a / (1.0 + r) ** t for t, a in ts)

    prev_r, prev_v = _GRID[0], npv(_GRID[0])
    for r in _GRID[1:]:
        v = npv(r)
        if prev_v == 0:
            return prev_r
        if prev_v * v < 0:
            return float(brentq(npv, prev_r, r, xtol=1e-12, rtol=1e-12, maxiter=200))
        prev_r, prev_v = r, v
    return prev_r if prev_v == 0 else None


def cagr(start: float, end: float, days: int) -> float | None:
    """(end/start)^(365/days) - 1."""
    if days <= 0 or start <= 0 or end < 0:
        return None
    return (end / start) ** (365.0 / days) - 1.0


def absolute_return(flows: Iterable[CashFlow], terminal: float) -> float | None:
    """(terminal value + money taken out - money put in) / money put in."""
    out = sum(-f.amount for f in flows if f.amount < 0)
    inflow = sum(f.amount for f in flows if f.amount > 0)
    if out <= 0:
        return None
    return (terminal + inflow - out) / out


# ----------------------------------------------------------- cash flows from a ledger

def ledger_cashflows(transactions: Iterable) -> list[CashFlow]:
    """BUY -> -(amount + charges); SELL -> +(amount - charges); DIVIDEND -> +(amount - charges).
    BONUS and SPLIT move no cash. `transactions` needs txn_date, txn_type, amount, charges."""
    flows = []
    for t in transactions:
        charges = float(t.charges or 0.0)
        amount = float(t.amount or 0.0)
        if t.txn_type == "BUY":
            flows.append(CashFlow(t.txn_date, -(amount + charges)))
        elif t.txn_type in ("SELL", "DIVIDEND"):
            flows.append(CashFlow(t.txn_date, amount - charges))
    return sorted(flows, key=lambda f: f.date)


# --------------------------------------------------------------------- your return

def compute_return(flows: Sequence[CashFlow], terminal_value: float, as_of: date) -> ReturnResult:
    """XIRR once there is at least a year of history, otherwise absolute return."""
    flows = [f for f in flows if f.amount]
    if not any(f.amount < 0 for f in flows):
        return ReturnResult("unavailable", reason="No purchases in the ledger.", as_of=as_of)
    start = min(f.date for f in flows)
    days = (as_of - start).days
    if days < MIN_DAYS_FOR_XIRR:
        val = absolute_return(flows, terminal_value)
        if val is None:
            return ReturnResult("unavailable", reason="Absolute return could not be computed.",
                                start_date=start, as_of=as_of, days=days)
        return ReturnResult("absolute", val, "Under 1 year of history, so absolute return is shown instead of XIRR.",
                            start, as_of, days)
    val = xirr(list(flows) + [CashFlow(as_of, terminal_value)])
    if val is None:
        return ReturnResult("unavailable", reason="XIRR could not be solved for these cash flows.",
                            start_date=start, as_of=as_of, days=days)
    return ReturnResult("xirr", val, None, start, as_of, days)


# ---------------------------------------------------------------- benchmark mimic

def tri_on_or_before(tri: pd.Series, d: date) -> tuple[date, float] | None:
    """Last index value on or before d (weekends/holidays use the previous close)."""
    idx = list(tri.index)
    i = bisect_right(idx, d)
    return (idx[i - 1], float(tri.iloc[i - 1])) if i else None


def benchmark_return(flows_by_asset: Mapping[str, Sequence[CashFlow]], tri_by_asset: Mapping[str, pd.Series],
                     as_of: date) -> ReturnResult:
    """Fair benchmark: put each of your cash flows into the index on the same date (units change
    by -CF / TRI), value the remaining units today, then compute the same return measure.
    With one index for every asset this is the plain benchmark XIRR; with a different index per
    asset it is a blended 'category' benchmark."""
    all_flows: list[CashFlow] = []
    terminal = 0.0
    stale_note = None
    for asset_id, flows in flows_by_asset.items():
        tri = tri_by_asset.get(asset_id)
        if tri is None or len(tri) == 0:
            return ReturnResult("unavailable", reason="Index data is not loaded for this benchmark.", as_of=as_of)
        units = 0.0
        for f in flows:
            hit = tri_on_or_before(tri, f.date)
            if hit is None:
                return ReturnResult("unavailable", as_of=as_of,
                                    reason=f"Index data starts after your first cash flow ({f.date.isoformat()}).")
            units += -f.amount / hit[1]
        end = tri_on_or_before(tri, as_of)
        if end is None:
            return ReturnResult("unavailable", reason="Index data has no value on or before the as-of date.", as_of=as_of)
        if (as_of - end[0]).days > 5:
            stale_note = f"Index data ends on {end[0].isoformat()}, older than the as-of date."
        terminal += units * end[1]
        all_flows.extend(flows)
    if terminal < 0:
        return ReturnResult("unavailable", reason="Withdrawals exceed what the benchmark would hold.", as_of=as_of)
    res = compute_return(all_flows, terminal, as_of)
    if stale_note and res.kind != "unavailable":
        res.reason = f"{res.reason} {stale_note}".strip() if res.reason else stale_note
    return res


def excess_return(yours: ReturnResult, bench: ReturnResult) -> float | None:
    """yours - benchmark, only when both use the same measure (both XIRR or both absolute)."""
    if yours.value is None or bench.value is None or yours.kind != bench.kind:
        return None
    return yours.value - bench.value
