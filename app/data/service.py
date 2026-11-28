"""Enrich a stored portfolio with market data: classification, prices/NAVs, values, as-of date.

Network access goes through `Fetchers` so tests and offline demos can swap it out. Any fetch
failure falls back to cached data; with no cache the asset is marked unsupported with a reason.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.data import navs, prices
from app.data.errors import DataLoadError
from app.data.mapping import Nifty500, classify_stock, is_etf_symbol
from app.db import models as m


@dataclass
class Fetchers:
    stock_history: Callable[[str, int], pd.DataFrame] = prices.fetch_stock_history_yf
    mf_history: Callable[[str], pd.DataFrame] = navs.fetch_mf_history_mfapi
    amfi_navall: Callable[[], str] = navs.fetch_amfi_navall


@dataclass
class EnrichmentReport:
    as_of_date: date | None = None
    warnings: list[str] = field(default_factory=list)


def _stale(latest: date | None, today: date, max_age_days: int) -> bool:
    return latest is None or latest < today - timedelta(days=max_age_days)


def enrich_portfolio(session: Session, portfolio_id: str, fetchers: Fetchers | None = None,
                     n500: Nifty500 | None = None, offline: bool = False,
                     today: date | None = None, amfi_cache_file=None) -> EnrichmentReport:
    cfg = get_config()["market_data"]
    today = today or date.today()
    fetchers = fetchers or Fetchers()
    report = EnrichmentReport()
    latest_dates: list[date] = []

    amfi_table = None
    holdings = session.execute(select(m.Holding, m.Asset).join(m.Asset, m.Asset.asset_id == m.Holding.asset_id)
                               .where(m.Holding.portfolio_id == portfolio_id)).all()
    if any(a.kind == "MF" for _, a in holdings):
        amfi_table = navs.load_amfi_table(fetcher=_fail if offline else fetchers.amfi_navall,
                                          cache_file=amfi_cache_file)
        if amfi_table is None:
            report.warnings.append("AMFI NAV file unavailable: fund values use the CAS statement valuation.")

    for h, a in holdings:
        if a.kind == "STOCK":
            _enrich_stock(session, h, a, fetchers, n500, offline, today, cfg, report, latest_dates)
        else:
            _enrich_fund(session, h, a, fetchers, amfi_table, offline, today, cfg, report, latest_dates)

    portfolio = session.get(m.Portfolio, portfolio_id)
    if latest_dates:
        portfolio.as_of_date = max(latest_dates)
    report.as_of_date = portfolio.as_of_date
    session.commit()
    return report


def _fail() -> str:
    raise DataLoadError("offline")


def _enrich_stock(session, h, a, fetchers, n500, offline, today, cfg, report, latest_dates):
    name, sector = classify_stock(a.ticker, a.isin, n500)
    a.sector = sector
    if name and not a.name or (name and a.name == a.ticker):
        a.name = name
    if is_etf_symbol(a.ticker):
        h.supported, h.reason = False, "ETF: shown by value, excluded from risk metrics."
    else:
        h.supported, h.reason = True, None
    if h.quantity <= 0:
        h.value = 0.0   # closed position: nothing to price
        return

    latest = prices.latest_price(session, a.asset_id)
    if not offline and _stale(latest[0] if latest else None, today, cfg["cache_max_age_days"]):
        try:
            df = fetchers.stock_history(prices.yf_ticker(a.ticker, a.exchange), cfg["history_years"])
            prices.store_prices(session, a.asset_id, df)
            latest = prices.latest_price(session, a.asset_id)
        except DataLoadError:
            if latest:
                report.warnings.append(f"{a.ticker}: could not refresh prices, using cached prices "
                                       f"from {latest[0].isoformat()}.")
    if latest is None:
        h.value, h.supported = None, False
        h.reason = "No price history found for this symbol. Check the symbol; excluded from metrics."
        report.warnings.append(f"{a.ticker}: no price history found, so it is excluded from metrics.")
        return
    h.value = round(h.quantity * latest[1], 2)
    latest_dates.append(latest[0])


def _enrich_fund(session, h, a, fetchers, amfi_table, offline, today, cfg, report, latest_dates):
    row = navs.find_scheme(amfi_table, a.isin, a.amfi_code) if amfi_table is not None else None
    if row is not None:
        a.amfi_code = a.amfi_code or str(row["amfi_code"])
        a.category = row["category"] or a.category
        ok, reason = navs.category_supported(a.category)
        if ok is not None:   # AMFI's own category beats name keywords
            h.supported, h.reason = ok, reason
    if h.quantity <= 0:
        h.value = 0.0
        return

    latest = prices.latest_price(session, a.asset_id)
    if a.amfi_code and not offline and _stale(latest[0] if latest else None, today, cfg["cache_max_age_days"]):
        try:
            prices.store_prices(session, a.asset_id, fetchers.mf_history(a.amfi_code))
            latest = prices.latest_price(session, a.asset_id)
        except DataLoadError:
            if latest:
                report.warnings.append(f"{a.name}: could not refresh NAV history, using cached NAVs.")
    nav, nav_date = None, None
    if row is not None:                       # AMFI daily file is the most current NAV
        nav, nav_date = float(row["nav"]), row["nav_date"]
    elif latest:
        nav_date, nav = latest
    if nav is not None:
        h.value = round(h.quantity * nav, 2)
        latest_dates.append(nav_date)
    elif h.value is not None:
        report.warnings.append(f"{a.name}: no market NAV available, so the CAS statement valuation is shown.")
    if not a.amfi_code and latest is None:
        report.warnings.append(f"{a.name}: could not map to an AMFI code, so NAV history is unavailable.")
