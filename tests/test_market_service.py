"""Phase 3 + 4 integration (SQLite in memory, fake network). Needs SQLAlchemy installed."""
import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import select

from app.analytics.returns import cagr
from app.data.benchmarks import import_benchmark_dir, load_benchmark, store_benchmark
from app.data.errors import DataLoadError
from app.data.mapping import load_nifty500
from app.data.prices import latest_price, load_prices, store_prices
from app.data.service import Fetchers, enrich_portfolio
from app.db import models as m
from app.db.cache import params_hash
from app.db.repository import create_portfolio_from_ledger, replace_cas_ledger
from app.db.session import get_engine, init_db, make_session_factory
from app.parsers.cas_parser import parse_cas_dict
from app.parsers.csv_parser import parse_ledger_bytes, parse_ledger_file
from app.services.performance import get_performance

FIX = Path(__file__).parent / "fixtures"
END = date(2024, 6, 28)
TODAY = date(2024, 6, 30)
HEADER = "txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount\n"


@pytest.fixture
def session():
    engine = get_engine("sqlite:///:memory:")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def hist(last_close, end=END, days=5):
    rows = [(end - timedelta(days=days - 1 - i), last_close, last_close) for i in range(days)]
    return pd.DataFrame(rows, columns=["date", "close", "adj_close"])


def daily_index(start, end, growth, base=100.0):
    return pd.Series({start + timedelta(i): base * (1 + growth) ** (i / 365) for i in range((end - start).days + 1)})


def fake_fetchers(close=150.0, fail_for=()):
    def stock(ticker, years):
        if ticker in fail_for:
            raise DataLoadError("no data")
        return hist(close)
    return Fetchers(stock_history=stock, mf_history=lambda code: hist(150.0),
                    amfi_navall=lambda: NAVALL)


NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Alpha Mutual Fund

100001;INF000000001;-;Alpha Bluechip Fund - Direct Plan - Growth;150.0;28-Jun-2024

Open Ended Schemes(Debt Scheme - Liquid Fund)

Beta Mutual Fund

200002;INF000000010;-;Beta Liquid Fund - Direct Growth;100.0;28-Jun-2024
"""


def stock_portfolio(session, text):
    return create_portfolio_from_ledger(session, parse_ledger_bytes((HEADER + text).encode(), "x.csv"))


def cas_dict(isin, name, units, nav_value):
    return {"cas_type": "DETAILED", "folios": [{"schemes": [{
        "scheme": name, "isin": isin, "amfi": None, "type": "EQUITY", "open": 0, "close": units,
        "valuation": {"date": date(2024, 6, 28), "value": nav_value},
        "transactions": [{"date": date(2023, 1, 2), "type": "PURCHASE", "units": units,
                          "amount": 1000, "nav": 100}]}]}]}


# ------------------------------------------------------------------ storage

def test_prices_roundtrip_and_replace(session):
    store_prices(session, "X", hist(100.0))
    assert len(load_prices(session, "X")) == 5 and latest_price(session, "X") == (END, 100.0)
    store_prices(session, "X", hist(120.0, days=3))          # replaces, does not append
    assert len(load_prices(session, "X")) == 3 and latest_price(session, "X")[1] == 120.0
    assert latest_price(session, "NOPE") is None


def test_benchmark_roundtrip_and_directory_import(session, tmp_path):
    (tmp_path / "nifty50.csv").write_text("Date,Total Returns Index\n02 Jan 2024,100\n03 Jan 2024,101\n")
    (tmp_path / "ind_nifty500list.csv").write_text("Company Name,Industry,Symbol,Series,ISIN Code\n")
    (tmp_path / "broken.csv").write_text("a,b\n1,2\n")
    report = import_benchmark_dir(session, tmp_path)
    assert report["NIFTY50"].startswith("ok: 2 rows") and report["BROKEN"].startswith("error")
    assert "IND_NIFTY500LIST" not in report
    s = load_benchmark(session, "NIFTY50")
    assert list(s.index) == [date(2024, 1, 2), date(2024, 1, 3)] and list(s.values) == [100.0, 101.0]
    assert len(load_benchmark(session, "NOPE")) == 0


# --------------------------------------------------------------- enrichment

def test_enrich_stocks_values_sector_and_as_of(session, tmp_path):
    n500 = tmp_path / "n500.csv"
    n500.write_text("Company Name,Industry,Symbol,Series,ISIN Code\n"
                    "Infosys Ltd.,Information Technology,INFY,EQ,INE009A01021\n")
    p = create_portfolio_from_ledger(session, parse_ledger_file(FIX / "good_ledger.csv"))
    rep = enrich_portfolio(session, p.id, fake_fetchers(150.0, fail_for=("500325.BO",)),
                           n500=load_nifty500(n500), today=TODAY)
    h = {x.asset_id: x for x in session.scalars(select(m.Holding))}
    assert h["INE009A01021"].value == 15 * 150.0 and h["INE009A01021"].supported is True
    assert h["INE467B01029"].value == 10 * 150.0
    assert session.get(m.Asset, "INE009A01021").sector == "Information Technology"
    assert session.get(m.Asset, "INE467B01029").sector == "Unclassified"
    # unknown symbol: no data and nothing cached -> unsupported with a reason, value None
    rel = h["INE002A01018"]
    assert rel.supported is False and rel.value is None and "No price history" in rel.reason
    assert any("500325" in w for w in rep.warnings)
    assert p.as_of_date == END and rep.as_of_date == END


def test_enrich_falls_back_to_cached_prices_when_fetch_fails(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    h = session.scalars(select(m.Holding)).one()
    assert h.value == 1500.0
    # a later run, cache is stale, network down: keeps cached value and warns
    rep = enrich_portfolio(session, p.id, fake_fetchers(fail_for=("INFY.NS",)), today=TODAY + timedelta(days=10))
    assert h.value == 1500.0 and h.supported is True
    assert any("using cached prices" in w for w in rep.warnings)


def test_enrich_offline_uses_only_cache(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    rep = enrich_portfolio(session, p.id, fake_fetchers(), offline=True, today=TODAY)
    h = session.scalars(select(m.Holding)).one()
    assert h.supported is False and h.value is None and rep.as_of_date is None


def test_enrich_marks_etf_unsupported_but_still_values_it(session):
    p = stock_portfolio(session, "2023-01-02,NIFTYBEES,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(200.0), today=TODAY)
    h = session.scalars(select(m.Holding)).one()
    assert h.supported is False and "ETF" in h.reason and h.value == 2000.0


def test_enrich_closed_position_needs_no_price(session):
    text = "2023-01-02,INFY,NSE,,BUY,10,100,0,\n2023-06-02,INFY,NSE,,SELL,10,120,0,\n"
    p = stock_portfolio(session, text)
    enrich_portfolio(session, p.id, fake_fetchers(), today=TODAY)
    h = session.scalars(select(m.Holding)).one()
    assert h.quantity == 0 and h.value == 0.0 and h.supported is True


def test_enrich_funds_use_amfi_category_and_latest_nav(session, tmp_path):
    p = create_portfolio_from_ledger(session, parse_ledger_bytes(
        (HEADER + "2023-01-02,INFY,NSE,,BUY,10,100,0,\n").encode(), "x.csv"))
    cas = parse_cas_dict({"cas_type": "DETAILED", "folios": [
        {"schemes": cas_dict("INF000000001", "Alpha Bluechip Fund", 10.0, 1300)["folios"][0]["schemes"]},
        {"schemes": cas_dict("INF000000010", "Beta Liquid Fund", 10.0, 1000)["folios"][0]["schemes"]}]})
    replace_cas_ledger(session, p.id, cas)
    enrich_portfolio(session, p.id, fake_fetchers(), today=TODAY, amfi_cache_file=tmp_path / "navall.txt")
    h = {x.asset_id: x for x in session.scalars(select(m.Holding))}
    eq = h["INF000000001"]
    assert eq.value == 1500.0 and eq.supported is True            # 10 units x AMFI NAV 150
    assert session.get(m.Asset, "INF000000001").amfi_code == "100001"
    assert session.get(m.Asset, "INF000000001").category == "Equity Scheme - Large Cap Fund"
    assert h["INF000000010"].supported is False and "excluded from risk metrics" in h["INF000000010"].reason
    assert (tmp_path / "navall.txt").exists()                     # snapshot saved for offline use
    assert p.as_of_date == END


def test_enrich_funds_offline_without_amfi_keeps_cas_value(session, tmp_path):
    p = create_portfolio_from_ledger(session, parse_ledger_bytes(
        (HEADER + "2023-01-02,INFY,NSE,,BUY,10,100,0,\n").encode(), "x.csv"))
    replace_cas_ledger(session, p.id, parse_cas_dict(cas_dict("INF000000001", "Alpha Bluechip Fund", 10.0, 1300)))
    rep = enrich_portfolio(session, p.id, fake_fetchers(), offline=True, amfi_cache_file=tmp_path / "none.txt")
    assert session.get(m.Holding, (p.id, "INF000000001")).value == 1300
    assert any("AMFI NAV file unavailable" in w for w in rep.warnings)


# --------------------------------------------------------------- performance

def test_performance_matches_cagr_and_index(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    store_benchmark(session, "NIFTY500", daily_index(date(2022, 12, 1), date(2024, 7, 31), 0.10))
    session.commit()
    perf = get_performance(session, p.id, "NIFTY500")
    days = (END - date(2023, 1, 2)).days
    assert perf["status"] == "ok" and perf["as_of"] == "2024-06-28"
    assert perf["portfolio"]["kind"] == "xirr"
    assert perf["portfolio"]["value"] == pytest.approx(cagr(1000, 1500, days), abs=1e-6)
    assert perf["benchmark_result"]["value"] == pytest.approx(0.10, abs=1e-6)
    assert perf["excess"] == pytest.approx(cagr(1000, 1500, days) - 0.10, abs=1e-6)
    assert perf["assets"][0]["index"] == "NIFTY500"
    assert perf["coverage"]["included_share"] == 1.0 and perf["coverage"]["excluded"] == []


def test_performance_without_index_data_still_returns_your_xirr(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    perf = get_performance(session, p.id, "NIFTY50")
    assert perf["portfolio"]["kind"] == "xirr"
    assert perf["benchmark_result"]["kind"] == "unavailable" and perf["excess"] is None


def test_performance_excludes_unsupported_and_reports_coverage(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n2023-01-02,NIFTYBEES,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    perf = get_performance(session, p.id, "NIFTY500")
    cov = perf["coverage"]
    assert cov["included_value"] == 1500.0 and cov["total_value"] == 3000.0 and cov["included_share"] == 0.5
    assert cov["excluded"][0]["name"] == "NIFTYBEES" and "ETF" in cov["excluded"][0]["reason"]


def test_performance_under_one_year_is_absolute(session):
    p = stock_portfolio(session, "2024-03-01,INFY,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    perf = get_performance(session, p.id, "NIFTY500")
    assert perf["portfolio"]["kind"] == "absolute" and perf["portfolio"]["value"] == pytest.approx(0.5)


def test_performance_category_benchmark_for_funds(session, tmp_path):
    p = create_portfolio_from_ledger(session, parse_ledger_bytes(
        (HEADER + "2023-01-02,INFY,NSE,,BUY,10,100,0,\n").encode(), "x.csv"))
    replace_cas_ledger(session, p.id, parse_cas_dict(cas_dict("INF000000001", "Alpha Bluechip Fund", 10.0, 1300)))
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY, amfi_cache_file=tmp_path / "n.txt")
    store_benchmark(session, "NIFTY100", daily_index(date(2022, 12, 1), date(2024, 7, 31), 0.12))
    store_benchmark(session, "NIFTY500", daily_index(date(2022, 12, 1), date(2024, 7, 31), 0.10))
    session.commit()
    perf = get_performance(session, p.id, "CATEGORY")
    by_id = {a["asset_id"]: a for a in perf["assets"]}
    assert by_id["INF000000001"]["index"] == "NIFTY100"            # Large Cap Fund -> Nifty 100
    assert by_id["INF000000001"]["benchmark_result"]["value"] == pytest.approx(0.12, abs=1e-6)
    assert by_id["NSE:INFY"]["index"] == "NIFTY500"                 # stocks use the default index
    with pytest.raises(ValueError):
        get_performance(session, p.id, "SENSEX")


def test_performance_before_market_data_is_unavailable(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    perf = get_performance(session, p.id, "NIFTY500")
    assert perf["status"] == "unavailable" and perf["as_of"] is None


# --------------------------------------------------------------------- cache

def test_cache_reused_until_data_version_changes(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    first = get_performance(session, p.id, "NIFTY500")
    holding = session.scalars(select(m.Holding)).one()
    holding.value = 9999.0
    session.commit()
    assert get_performance(session, p.id, "NIFTY500") == first          # cache hit: old value
    p.data_version += 1
    session.commit()
    assert get_performance(session, p.id, "NIFTY500")["coverage"]["included_value"] == 9999.0
    assert session.scalars(select(m.MetricsCache)).one().data_version == p.data_version


def test_cache_invalidated_by_new_market_date_and_new_index_data(session):
    p = stock_portfolio(session, "2023-01-02,INFY,NSE,,BUY,10,100,0,\n")
    enrich_portfolio(session, p.id, fake_fetchers(150.0), today=TODAY)
    first = get_performance(session, p.id, "NIFTY500")
    store_benchmark(session, "NIFTY500", daily_index(date(2022, 12, 1), date(2024, 7, 31), 0.10))
    session.commit()
    second = get_performance(session, p.id, "NIFTY500")                 # index data changed -> recomputed
    assert first["benchmark_result"]["kind"] == "unavailable" and second["benchmark_result"]["kind"] == "xirr"


def test_params_hash_is_stable_and_order_independent():
    assert params_hash({"a": 1, "b": 2}) == params_hash({"b": 2, "a": 1})
    assert params_hash({"a": 1}) != params_hash({"a": 2})
    assert params_hash(None) == params_hash({})
