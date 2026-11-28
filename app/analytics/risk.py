"""Risk metrics on daily returns. Pure functions.

Back-test of CURRENT holdings: today's weights held constant over the last year of adjusted
closes / NAVs. It is not the investor's actual history.
"""
from __future__ import annotations

from datetime import date
from typing import Mapping

import numpy as np
import pandas as pd

TRADING_DAYS = 252
MIN_COMMON_OBS = 30   # fewer overlapping days than this makes beta / ratios meaningless


def _dt(s: pd.Series) -> pd.Series:
    s = s.copy()
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def to_returns(prices: pd.Series) -> pd.Series:
    """Simple daily returns from a price/NAV/TRI series (date-indexed)."""
    return _dt(prices).pct_change().dropna()


def build_return_matrix(prices: Mapping[str, pd.Series], as_of: date, window_days: int = 365,
                        min_days: int = 126) -> tuple[pd.DataFrame, dict[str, str]]:
    """Daily returns over [as_of - window_days, as_of], one column per asset.
    Assets with fewer than `min_days` return observations are left out, with a reason."""
    start = pd.Timestamp(as_of) - pd.Timedelta(days=window_days)
    end = pd.Timestamp(as_of)
    cols: dict[str, pd.Series] = {}
    excluded: dict[str, str] = {}
    for aid, s in prices.items():
        s = _dt(s.dropna())
        r = s[s.index <= end].pct_change().dropna()
        r = r[r.index >= start]
        if len(r) < min_days:
            excluded[aid] = f"Only {len(r)} trading days of history in the last year (need {min_days})."
        else:
            cols[aid] = r
    return (pd.DataFrame(cols).sort_index() if cols else pd.DataFrame()), excluded


def portfolio_daily_returns(returns: pd.DataFrame, weights: Mapping[str, float]) -> pd.Series:
    """sum(weight x asset return) per day. If an asset has no return that day (holiday mismatch
    between a fund and a stock), the weights of the others are rescaled for that day."""
    if returns.empty:
        return pd.Series(dtype=float)
    w = np.array([float(weights[c]) for c in returns.columns])
    R = returns.to_numpy(dtype=float)
    mask = ~np.isnan(R)
    denom = (mask * w).sum(axis=1)
    num = (np.where(mask, R, 0.0) * w).sum(axis=1)
    out = np.divide(num, denom, out=np.full(len(denom), np.nan), where=denom > 0)
    return pd.Series(out, index=returns.index).dropna()


def volatility(r: pd.Series) -> float | None:
    """stdev(daily returns) x sqrt(252)."""
    return float(r.std(ddof=1) * np.sqrt(TRADING_DAYS)) if len(r) >= 2 else None


def growth_of_100(r: pd.Series) -> pd.Series:
    return 100.0 * (1.0 + r).cumprod()


def drawdown_series(r: pd.Series) -> pd.Series:
    """V / running peak - 1, where V starts at 1 before the first return."""
    v = (1.0 + r).cumprod()
    peak = np.maximum.accumulate(np.concatenate([[1.0], v.to_numpy()]))[1:]
    return pd.Series(v.to_numpy() / peak - 1.0, index=r.index)


def max_drawdown(r: pd.Series) -> float | None:
    return float(drawdown_series(r).min()) if len(r) else None


def current_drawdown(r: pd.Series) -> float | None:
    return float(drawdown_series(r).iloc[-1]) if len(r) else None


def annualised_return(r: pd.Series) -> float | None:
    if not len(r):
        return None
    total = float((1.0 + r).prod())
    return total ** (TRADING_DAYS / len(r)) - 1.0 if total > 0 else None


def beta(p: pd.Series, b: pd.Series) -> float | None:
    """cov(portfolio, benchmark) / var(benchmark) on common dates."""
    both = pd.concat([p, b], axis=1, join="inner").dropna()
    if len(both) < MIN_COMMON_OBS:
        return None
    var = both.iloc[:, 1].var(ddof=1)
    return float(both.iloc[:, 0].cov(both.iloc[:, 1]) / var) if var > 0 else None


def sharpe(r: pd.Series, risk_free: float) -> float | None:
    """(annualised return - risk-free) / volatility."""
    ann, vol = annualised_return(r), volatility(r)
    return (ann - risk_free) / vol if ann is not None and vol else None


def risk_ratios(p: pd.Series, b: pd.Series) -> dict[str, float | None]:
    """Volatility ratio, drawdown ratio and beta against the benchmark on common dates."""
    both = pd.concat([p, b], axis=1, join="inner").dropna()
    out = {"vol_ratio": None, "dd_ratio": None, "beta": None, "common_days": len(both)}
    if len(both) < MIN_COMMON_OBS:
        return out
    pp, bb = both.iloc[:, 0], both.iloc[:, 1]
    vb, db = volatility(bb), max_drawdown(bb)
    if vb:
        out["vol_ratio"] = volatility(pp) / vb
    if db:   # both drawdowns are <= 0; a benchmark with no drawdown gives no ratio
        out["dd_ratio"] = max_drawdown(pp) / db
    out["beta"] = beta(pp, bb)
    return out
