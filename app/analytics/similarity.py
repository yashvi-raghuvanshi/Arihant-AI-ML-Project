"""Correlation and 'similar behaviour' between holdings. Pure functions.

Funds are compared by category and by daily-return correlation only. This is NOT
underlying-holdings overlap, and must never be described that way.
"""
from __future__ import annotations

from itertools import combinations
from typing import Mapping

import numpy as np
import pandas as pd

MIN_OVERLAP = 60  # daily observations needed for a pairwise correlation


def correlation_matrix(returns: pd.DataFrame) -> pd.DataFrame:
    if returns.shape[1] == 0:
        return pd.DataFrame()
    return returns.corr(min_periods=MIN_OVERLAP)


def _pairs(corr: pd.DataFrame):
    for a, b in combinations(list(corr.columns), 2):
        yield a, b, corr.loc[a, b]


def weighted_avg_correlation(corr: pd.DataFrame, weights: Mapping[str, float]) -> float | None:
    """sum(w_i w_j rho_ij) / sum(w_i w_j) over pairs i<j. None with fewer than two assets."""
    num = den = 0.0
    for a, b, rho in _pairs(corr):
        if np.isnan(rho):
            continue
        w = weights.get(a, 0.0) * weights.get(b, 0.0)
        num += w * rho
        den += w
    return num / den if den > 0 else None


def similar_fund_pairs(fund_ids: list[str], categories: Mapping[str, str | None],
                       corr: pd.DataFrame, threshold: float = 0.95) -> list[dict]:
    """Pairs of funds in the same category, or with return correlation >= threshold."""
    out = []
    for a, b in combinations(fund_ids, 2):
        ca, cb = categories.get(a), categories.get(b)
        rho = float(corr.loc[a, b]) if a in corr.columns and b in corr.columns else float("nan")
        rho = None if np.isnan(rho) else rho
        if ca and ca == cb:
            out.append({"a": a, "b": b, "reason": "same_category", "category": ca, "correlation": rho})
        elif rho is not None and rho >= threshold:
            out.append({"a": a, "b": b, "reason": "high_correlation", "category": None, "correlation": rho})
    return out


def similar_share(pairs: list[dict], fund_values: Mapping[str, float]) -> float | None:
    """Share of total fund value that sits in at least one similar pair. None if there are no funds."""
    total = sum(fund_values.values())
    if total <= 0:
        return None
    in_pairs = {x for p in pairs for x in (p["a"], p["b"])}
    return sum(v for k, v in fund_values.items() if k in in_pairs) / total


def comovement_pairs(corr: pd.DataFrame, stock_weights: Mapping[str, float],
                     min_weight: float = 0.05, min_corr: float = 0.75) -> list[dict]:
    """Stock pairs that each exceed min_weight and move together (correlation > min_corr)."""
    big = [s for s, w in stock_weights.items() if w > min_weight and s in corr.columns]
    return [{"a": a, "b": b, "correlation": float(corr.loc[a, b])}
            for a, b in combinations(big, 2)
            if not np.isnan(corr.loc[a, b]) and corr.loc[a, b] > min_corr]
