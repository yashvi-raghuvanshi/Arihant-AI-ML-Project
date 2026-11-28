"""Concentration: HHI, effective holdings, sector weights. Pure functions."""
from __future__ import annotations

from typing import Iterable, Mapping

DIVERSIFIED_FUND = "Diversified fund"
UNCLASSIFIED = "Unclassified"
THEMATIC_OTHER = "Thematic fund (other)"
# Buckets that never count as a "known sector" for the largest-sector check and sector flag.
NOT_A_KNOWN_SECTOR = {DIVERSIFIED_FUND, UNCLASSIFIED, THEMATIC_OTHER}


def normalise(values: Mapping[str, float]) -> dict[str, float]:
    total = sum(v for v in values.values() if v and v > 0)
    return {k: (v / total if total and v and v > 0 else 0.0) for k, v in values.items()}


def hhi(stock_weights: Iterable[float], fund_weights_k: Iterable[tuple[float, int]]) -> float | None:
    """sum(stock w^2) + sum(fund w^2 / k). k = 30 for diversified funds, 1 for sector/thematic."""
    total = sum(w * w for w in stock_weights) + sum(w * w / k for w, k in fund_weights_k)
    return total if total > 0 else None


def effective_holdings(h: float | None) -> float | None:
    return 1.0 / h if h else None


def sector_breakdown(items: Iterable[tuple[str, float]]) -> list[tuple[str, float]]:
    """[(sector, weight)] summed per sector, largest first."""
    acc: dict[str, float] = {}
    for sector, w in items:
        acc[sector] = acc.get(sector, 0.0) + w
    return sorted(acc.items(), key=lambda t: (-t[1], t[0]))


def largest_known_sector(breakdown: Iterable[tuple[str, float]]) -> tuple[str, float] | None:
    known = [(s, w) for s, w in breakdown if s not in NOT_A_KNOWN_SECTOR]
    return max(known, key=lambda t: t[1]) if known else None


def fund_sector(name: str, keywords: Mapping[str, list[str]]) -> str:
    """Sector label for a thematic/sector fund from its name, e.g. 'Banking' -> 'Financial Services'."""
    low = (name or "").lower()
    for sector, words in keywords.items():
        if any(w.lower() in low for w in words):
            return sector
    return THEMATIC_OTHER
