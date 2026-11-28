"""Persistence for parsed ledgers. Raw files are never stored; only parsed rows."""
from __future__ import annotations

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from app.db import models as m
from app.parsers.csv_parser import ParsedLedger


def _add_assets(session: Session, ledger: ParsedLedger) -> None:
    for info in ledger.assets.values():
        if session.get(m.Asset, info.asset_id) is None:  # never overwrite enriched rows
            session.add(m.Asset(asset_id=info.asset_id, kind=info.kind, isin=info.isin,
                                ticker=info.ticker, exchange=info.exchange, amfi_code=info.amfi_code,
                                name=info.name or info.ticker))


def _add_rows(session: Session, portfolio_id: str, ledger: ParsedLedger) -> None:
    _add_assets(session, ledger)
    for t in ledger.transactions:
        session.add(m.Transaction(
            portfolio_id=portfolio_id, asset_id=t.asset_id, txn_date=t.txn_date, txn_type=t.txn_type,
            quantity=t.quantity, price=t.price, charges=t.charges, amount=t.amount, source=t.source))
    for h in ledger.holdings:
        session.add(m.Holding(portfolio_id=portfolio_id, asset_id=h.asset_id,
                              quantity=h.quantity, cost=h.cost, value=h.value, supported=h.supported,
                              reason=h.reason, xirr_available=h.xirr_available, xirr_reason=h.xirr_reason))


def create_portfolio_from_ledger(session: Session, ledger: ParsedLedger) -> m.Portfolio:
    portfolio = m.Portfolio(data_version=1)
    session.add(portfolio)
    session.flush()  # assigns the UUID4 id
    _add_rows(session, portfolio.id, ledger)
    session.commit()
    return portfolio


def _replace_source(session: Session, portfolio_id: str, ledger: ParsedLedger,
                    source: str, kind: str) -> m.Portfolio:
    portfolio = session.get(m.Portfolio, portfolio_id)
    if portfolio is None:
        raise KeyError(portfolio_id)
    session.execute(delete(m.Transaction).where(
        m.Transaction.portfolio_id == portfolio_id, m.Transaction.source == source))
    kind_ids = select(m.Asset.asset_id).where(m.Asset.kind == kind)
    session.execute(delete(m.Holding).where(
        m.Holding.portfolio_id == portfolio_id, m.Holding.asset_id.in_(kind_ids)))
    session.execute(delete(m.MetricsCache).where(m.MetricsCache.portfolio_id == portfolio_id))
    session.execute(delete(m.InsightsCache).where(m.InsightsCache.portfolio_id == portfolio_id))
    _add_rows(session, portfolio_id, ledger)
    portfolio.data_version += 1
    session.commit()
    return portfolio


def replace_csv_ledger(session: Session, portfolio_id: str, ledger: ParsedLedger) -> m.Portfolio:
    """A new CSV upload replaces only CSV-sourced data (stocks); CAS data (funds) is untouched.
    Bumps data_version so cached metrics become stale."""
    return _replace_source(session, portfolio_id, ledger, "CSV", "STOCK")


def replace_cas_ledger(session: Session, portfolio_id: str, ledger: ParsedLedger) -> m.Portfolio:
    """A new CAS upload replaces only CAS-sourced data (funds); CSV stocks are untouched."""
    return _replace_source(session, portfolio_id, ledger, "CAS", "MF")


def delete_portfolio(session: Session, portfolio_id: str) -> bool:
    """Remove every row belonging to the portfolio, then any asset row no longer referenced
    by any portfolio and carrying no cached prices (so a user's tickers do not linger)."""
    if session.get(m.Portfolio, portfolio_id) is None:
        return False
    for model in (m.ChatLog, m.InsightsCache, m.MetricsCache, m.Holding, m.Transaction):
        session.execute(delete(model).where(model.portfolio_id == portfolio_id))
    session.execute(delete(m.Portfolio).where(m.Portfolio.id == portfolio_id))
    session.flush()
    used_txn = exists().where(m.Transaction.asset_id == m.Asset.asset_id)
    used_hold = exists().where(m.Holding.asset_id == m.Asset.asset_id)
    has_prices = exists().where(m.Price.asset_id == m.Asset.asset_id)
    session.execute(delete(m.Asset).where(~used_txn, ~used_hold, ~has_prices))
    session.commit()
    return True
