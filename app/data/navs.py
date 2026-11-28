
"""Mutual fund data: AMFI NAV file (latest NAV, ISIN->code, category) and mfapi.in history."""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

from app.config import get_config
from app.data.errors import DataLoadError
from app.data.prices import CANON

AMFI_COLUMNS = ["amfi_code", "isin_a", "isin_b", "name", "nav", "nav_date", "category"]
_CATEGORY_RE = re.compile(r"^(?:Open|Close|Interval) Ended Schemes?\s*\((.*)\)\s*$", re.I)


def http_get(url: str) -> str:
    timeout = get_config()["market_data"]["http_timeout_seconds"]
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 portfolio-intel-poc"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        raise DataLoadError(f"download failed ({type(exc).__name__})") from None


def parse_amfi_navall(text: str) -> pd.DataFrame:
    """NAVAll.txt: ';'-separated rows, category header lines in between."""
    rows, category = [], None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        mcat = _CATEGORY_RE.match(line)
        if mcat:
            category = mcat.group(1).strip()
            continue
        parts = [p.strip() for p in line.split(";")]
        if len(parts) < 6 or not parts[0].isdigit():
            continue
        try:
            if len(parts) >= 8:   # 2026 layout: code;isin;isin;name;plan;option;nav;date
                nav = float(parts[6])
                nav_date = datetime.strptime(parts[7], "%d-%b-%Y").date()
                name = " - ".join(x for x in (parts[3], parts[4], parts[5]) if x and x != "-")
            else:                 # older layout: code;isin;isin;name;nav;date
                nav = float(parts[4])
                nav_date = datetime.strptime(parts[5], "%d-%b-%Y").date()
                name = parts[3]
        except ValueError:
            continue  # "N.A." or bad date
        rows.append((parts[0], parts[1] if parts[1] != "-" else None,
                     parts[2] if parts[2] != "-" else None, name, nav, nav_date, category))
    if not rows:
        raise DataLoadError("AMFI NAV file had no usable rows")
    df = pd.DataFrame(rows, columns=AMFI_COLUMNS).astype(object)
    return df.where(df.notna(), None)  # missing ISIN/category stay None (never NaN, which is truthy)


def find_scheme(table: pd.DataFrame, isin: str | None = None, amfi_code: str | None = None):
    """Row (Series) for an ISIN (either column) or AMFI code, else None."""
    if amfi_code:
        hit = table[table["amfi_code"] == str(amfi_code)]
        if len(hit):
            return hit.iloc[0]
    if isin:
        hit = table[(table["isin_a"] == isin) | (table["isin_b"] == isin)]
        if len(hit):
            return hit.iloc[0]
    return None


def search_scheme_by_words(table: pd.DataFrame, words: list[str]):
    names = table["name"].str.lower()
    mask = pd.Series(True, index=table.index)
    for w in words:
        mask &= names.str.contains(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])")
    if "next" not in [w.lower() for w in words]:
        mask &= ~names.str.contains(r"\bnext\b")
    hit = table[mask]
    return hit.iloc[0] if len(hit) else None


def category_short(full: str | None) -> str | None:
    """'Equity Scheme - Large Cap Fund' -> 'Large Cap Fund'."""
    if not full:
        return None
    short = full.split(" - ", 1)[1].strip() if " - " in full else full.strip()
    low = full.lower()
    if low.startswith("index funds"):          # 2026 AMFI: "Index Funds - Equity Funds"
        return "Index Funds"
    if short.upper().startswith("ELSS"):       # "ELSS- Tax Saver Fund"
        return "ELSS"
    return short


def category_supported(full: str | None) -> tuple[bool | None, str | None]:
    """Equity schemes and equity index funds are supported. None = category unknown."""
    if not full:
        return None, None
    low = full.lower()
    if (low.startswith("equity scheme") or low.startswith("index funds - equity")
            or ("index fund" in low and low.startswith("other scheme"))):
        return True, None
    return False, f"Non-equity scheme ({full}): shown by value, excluded from risk metrics."


def fund_group(full_category: str | None) -> str:
    """'thematic' funds count k=1 in HHI; everything else is 'diversified' (k=30)."""
    return "thematic" if full_category and any(w in full_category.lower() for w in ("sectoral", "thematic")) else "diversified"


def parse_mfapi_history(payload) -> pd.DataFrame:
    """mfapi.in: {"meta": {...}, "data": [{"date": "dd-mm-yyyy", "nav": "12.34"}, ...]} (newest first)."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            raise DataLoadError("mfapi response was not JSON") from None
    rows = []
    for r in (payload or {}).get("data") or []:
        try:
            rows.append((datetime.strptime(r["date"], "%d-%m-%Y").date(), float(r["nav"])))
        except (KeyError, ValueError, TypeError):
            continue
    if not rows:
        raise DataLoadError("mfapi returned no NAV history")
    df = pd.DataFrame(rows, columns=["date", "close"]).drop_duplicates("date").sort_values("date")
    df["adj_close"] = df["close"]  # growth-plan NAVs already include reinvested gains
    return df.reset_index(drop=True)[CANON]


def fetch_amfi_navall() -> str:
    return http_get(get_config()["market_data"]["amfi_nav_url"])


def fetch_mf_history_mfapi(amfi_code: str) -> pd.DataFrame:
    url = get_config()["market_data"]["mfapi_url"].format(code=amfi_code)
    return parse_mfapi_history(http_get(url))


def load_amfi_table(fetcher=fetch_amfi_navall, cache_file: str | Path | None = None):
    """Fresh download (saved to the cache file), else the last saved file, else None."""
    from app.config import ROOT
    path = Path(cache_file) if cache_file else ROOT / get_config()["market_data"]["amfi_cache_file"]
    try:
        text = fetcher()
        table = parse_amfi_navall(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return table
    except DataLoadError:
        if path.exists():
            try:
                return parse_amfi_navall(path.read_text(encoding="utf-8"))
            except DataLoadError:
                return None
        return None
