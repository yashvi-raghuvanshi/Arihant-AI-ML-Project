"""Persistence: create, replace-CSV, delete-everything."""
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.db.repository import create_portfolio_from_ledger, delete_portfolio, replace_csv_ledger
from app.db.session import get_engine, init_db, make_session_factory
from app.parsers.csv_parser import parse_ledger_file

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def session():
    engine = get_engine("sqlite:///:memory:")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_create_portfolio_stores_parsed_rows(session):
    p = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    assert str(uuid.UUID(p.id, version=4)) == p.id
    assert p.data_version == 1
    assert count(session, m.Transaction) == 8
    assert count(session, m.Holding) == 3
    assert count(session, m.Asset) == 3
    assert {t.source for t in session.scalars(select(m.Transaction))} == {"CSV"}


def test_replace_csv_keeps_cas_data_and_bumps_version(session):
    p = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    session.add(m.Asset(asset_id="INF000X00001", kind="MF", name="Fund"))
    session.add(m.Transaction(portfolio_id=p.id, asset_id="INF000X00001", txn_date=date(2023, 1, 1),
                              txn_type="BUY", quantity=10, price=100, charges=0, amount=1000, source="CAS"))
    session.add(m.Holding(portfolio_id=p.id, asset_id="INF000X00001", quantity=10, cost=1000))
    session.add(m.MetricsCache(portfolio_id=p.id, metric="vol", params_hash="h", data_version=1,
                               config_version=1, json="{}"))
    session.commit()

    replace_csv_ledger(session, p.id, parse_ledger_file(FIX / "good_ledger.csv"))

    assert p.data_version == 2
    sources = [t.source for t in session.scalars(select(m.Transaction))]
    assert sources.count("CAS") == 1 and sources.count("CSV") == 8
    assert session.get(m.Holding, (p.id, "INF000X00001")) is not None  # fund holding untouched
    assert count(session, m.Holding) == 4
    assert count(session, m.MetricsCache) == 0  # stale cache dropped


def test_delete_removes_rows_from_every_table(session):
    p = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    session.add(m.MetricsCache(portfolio_id=p.id, metric="vol", params_hash="h", data_version=1,
                               config_version=1, json="{}"))
    session.add(m.InsightsCache(portfolio_id=p.id, input_hash="h", prompt_version="v1", json="[]"))
    session.add(m.ChatLog(portfolio_id=p.id, question="q", answer="a", guardrail_pass=True))
    session.commit()

    assert delete_portfolio(session, p.id) is True
    for model in (m.Portfolio, m.Transaction, m.Holding, m.MetricsCache, m.InsightsCache,
                  m.ChatLog, m.Asset):
        assert count(session, model) == 0, model.__tablename__
    assert delete_portfolio(session, p.id) is False  # already gone


def test_delete_keeps_assets_with_cached_prices(session):
    p = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    session.add(m.Price(asset_id="INE009A01021", date=date(2024, 1, 1), close=1500.0))
    session.commit()
    delete_portfolio(session, p.id)
    assert [a.asset_id for a in session.scalars(select(m.Asset))] == ["INE009A01021"]


def test_delete_one_portfolio_leaves_another(session):
    a = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    b = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    delete_portfolio(session, a.id)
    assert count(session, m.Portfolio) == 1
    assert count(session, m.Transaction) == 8
    assert count(session, m.Asset) == 3  # still used by b
    assert b.id != a.id


def test_replace_cas_keeps_csv_stocks_and_bumps_version(session):
    from app.db.repository import replace_cas_ledger
    from app.parsers.cas_parser import parse_cas_dict
    sys_cas = {"cas_type": "DETAILED", "folios": [{"schemes": [{
        "scheme": "XYZ Nifty 50 Index Fund", "isin": "INF000000001", "amfi": "1", "type": "EQUITY",
        "open": 0, "close": 10.0, "valuation": {"date": date(2024, 6, 28), "value": 1300},
        "transactions": [{"date": date(2024, 1, 5), "type": "PURCHASE", "units": 10.0,
                          "amount": 1000, "nav": 100}]}]}]}
    p = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    replace_cas_ledger(session, p.id, parse_cas_dict(sys_cas))
    assert p.data_version == 2
    assert count(session, m.Holding) == 4  # 3 stocks + 1 fund
    fund = session.get(m.Holding, (p.id, "INF000000001"))
    assert fund.value == 1300 and fund.xirr_available is True and fund.cost == 1000
    assert session.get(m.Asset, "INF000000001").kind == "MF"
    # second CAS upload replaces only the fund, never the stocks
    replace_cas_ledger(session, p.id, parse_cas_dict(sys_cas))
    assert p.data_version == 3
    assert count(session, m.Holding) == 4
    sources = [t.source for t in session.scalars(select(m.Transaction))]
    assert sources.count("CSV") == 8 and sources.count("CAS") == 1
