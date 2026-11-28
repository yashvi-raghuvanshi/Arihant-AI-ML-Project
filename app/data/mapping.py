"""Symbol/ISIN mapping, stock industry (Nifty 500 constituent list), ETF detection."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from app.config import get_config
from app.data.errors import DataLoadError

UNCLASSIFIED = "Unclassified"
# Heuristic only: names ending in BEES / ETF, or SETF* (e.g. NIFTYBEES, GOLDBEES, SETFNIF50).
_ETF_RE = re.compile(r"(BEES|ETF)$|^SETF")


@dataclass(frozen=True)
class IndexedStock:
    symbol: str
    name: str
    industry: str
    isin: str


@dataclass
class Nifty500:
    by_symbol: dict[str, IndexedStock]
    by_isin: dict[str, IndexedStock]

    def lookup(self, symbol: str | None, isin: str | None) -> IndexedStock | None:
        return self.by_isin.get(isin or "") or self.by_symbol.get((symbol or "").upper())


def load_nifty500(path: str | Path) -> Nifty500:
    """NSE Indices 'ind_nifty500list.csv': Company Name, Industry, Symbol, Series, ISIN Code."""
    try:
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except Exception:
        raise DataLoadError("could not read the Nifty 500 constituent csv") from None
    cols = {str(c).strip().lower(): c for c in df.columns}
    need = ("company name", "industry", "symbol", "isin code")
    if any(n not in cols for n in need):
        raise DataLoadError("Nifty 500 csv needs columns: Company Name, Industry, Symbol, ISIN Code")
    by_symbol, by_isin = {}, {}
    for _, r in df.iterrows():
        row = IndexedStock(r[cols["symbol"]].strip().upper(), r[cols["company name"]].strip(),
                           r[cols["industry"]].strip() or UNCLASSIFIED, r[cols["isin code"]].strip().upper())
        by_symbol[row.symbol] = row
        if row.isin:
            by_isin[row.isin] = row
    return Nifty500(by_symbol, by_isin)


def classify_stock(symbol: str | None, isin: str | None, n500: Nifty500 | None) -> tuple[str | None, str]:
    """(company name or None, sector). Anything not in the list is 'Unclassified'."""
    hit = n500.lookup(symbol, isin) if n500 else None
    return (hit.name, hit.industry) if hit else (None, UNCLASSIFIED)


def is_etf_symbol(symbol: str | None) -> bool:
    return bool(symbol and _ETF_RE.search(symbol.upper()))


def category_benchmark(category_short: str | None) -> str:
    cfg = get_config()
    return str(cfg["category_benchmarks"].get(category_short or "", cfg["default_benchmark"])).upper()
