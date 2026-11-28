"""Phases 5 + 6 through the DB layer (SQLite in memory, synthetic prices). Needs SQLAlchemy."""
from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.data.benchmarks import store_benchmark
from app.data.mapping import load_nifty500
from app.data.service import Fetchers, enrich_portfolio
from app.db import models as m
from app.db.repository import create_portfolio_from_ledger, replace_cas_ledger
from app.db.session import get_engine, init_db, make_session_factory
from app.parsers.cas_parser import parse_cas_dict
from app.parsers.csv_parser import ParsedLedger, parse_ledger_bytes
from app.services.health import get_flags, get_health_score
from app.services.metrics import get_concentration, get_risk, get_similarity, get_summary, get_top_holdings

END = date(2024, 6, 28)
HEADER = "txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount\n"


@pytest.fixture
def session():
    engine = get_engine("sqlite:///:memory:")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def synthetic(seed, start="2023-01-02", drift=0.0004, vol=0.012, base=100.0):
    idx = pd.bdate_range(start, END)
    r = np.random.default_rng(seed).normal(drift, vol, len(idx))
    close = base * np.cumprod(1 + r)
    return pd.DataFrame({"date": [d.date() for d in idx], "close": close, "adj_close": close})


def seed_of(text):
    return sum(ord(c) * (i + 1) for i, c in enumerate(str(text)))


def const_hist(price, days=5):
    idx = pd.bdate_range(end=END, periods=days)
    return pd.DataFrame({"date": [d.date() for d in idx], "close": price, "adj_close": price})


def tri_series(seed=99, start="2022-06-01"):
    df = synthetic(seed, start=start, drift=0.0004, vol=0.009, base=30000.0)
    return pd.Series(df["close"].to_numpy(), index=df["date"])


NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Alpha Mutual Fund

100001;INF000000001;-;Alpha Bluechip Fund - Direct Plan - Growth;150.0;28-Jun-2024
100002;INF000000002;-;Delta Large Cap Fund - Direct Plan - Growth;120.0;28-Jun-2024

Open Ended Schemes(Equity Scheme - Sectoral/Thematic)

Gamma Mutual Fund

100020;INF000000020;-;Gamma Banking Fund - Direct Plan - Growth;100.0;28-Jun-2024
"""


def n500_file(tmp_path, rows):
    p = tmp_path / "n500.csv"
    p.write_text("Company Name,Industry,Symbol,Series,ISIN Code\n" +
                 "".join(f"{s} Ltd.,{sector},{s},EQ,\n" for s, sector in rows))
    return load_nifty500(p)


def fetchers(prices=None, mf=None):
    """prices: {yf ticker: price} for constant series; otherwise random walks."""
    def stock(ticker, years):
        if prices and ticker in prices:
            return const_hist(prices[ticker])
        return synthetic(seed_of(ticker))
    def fund(code):
        return mf[code] if mf and code in mf else synthetic(seed_of(code))
    return Fetchers(stock_history=stock, mf_history=fund, amfi_navall=lambda: NAVALL)


def build(session, tmp_path, stocks, fund_units=None, prices=None, mf=None, sectors=None, buy_date="2023-01-02"):
    """stocks: {symbol: qty}; fund_units: {isin: units} loaded as a CAS."""
    text = "".join(f"{buy_date},{s},NSE,,BUY,{q},100,0,\n" for s, q in stocks.items())
    ledger = parse_ledger_bytes((HEADER + text).encode(), "x.csv") if stocks else ParsedLedger()
    p = create_portfolio_from_ledger(session, ledger)
    if fund_units:
        names = {"INF000000001": "Alpha Bluechip Fund", "INF000000002": "Delta Large Cap Fund",
                 "INF000000020": "Gamma Banking Fund"}
        schemes = [{"scheme": names[isin], "isin": isin, "amfi": None, "type": "EQUITY", "open": 0, "close": u,
                    "valuation": {"date": END, "value": u * 100},
                    "transactions": [{"date": date.fromisoformat(buy_date), "type": "PURCHASE", "units": u,
                                      "amount": u * 100, "nav": 100}]} for isin, u in fund_units.items()]
        replace_cas_ledger(session, p.id, parse_cas_dict({"cas_type": "DETAILED", "folios": [{"schemes": schemes}]}))
    enrich_portfolio(session, p.id, fetchers(prices, mf), n500=sectors, today=date(2024, 6, 30),
                     amfi_cache_file=tmp_path / "navall.txt")
    return p


# ------------------------------------------------------------- concentration

def test_concentration_hand_worked(session, tmp_path):
    n500 = n500_file(tmp_path, [("AAA", "S1"), ("BBB", "S2")])
    p = build(session, tmp_path, {"AAA": 10, "BBB": 10}, prices={"AAA.NS": 300.0, "BBB.NS": 100.0}, sectors=n500)
    c = get_concentration(session, p.id)
    assert [x["name"] for x in c["positions"]] == ["AAA Ltd.", "BBB Ltd."]   # company names from the Nifty 500 list
    assert [round(x["weight"], 4) for x in c["positions"]] == [0.75, 0.25]
    assert c["hhi"] == pytest.approx(0.75 ** 2 + 0.25 ** 2)                   # 0.625
    assert c["effective_holdings"] == pytest.approx(1 / 0.625)                # 1.6
    assert c["largest_stock"] == {"name": "AAA Ltd.", "weight": pytest.approx(0.75)}
    assert c["largest_sector"]["name"] == "S1" and c["largest_sector"]["weight"] == pytest.approx(0.75)
    assert c["coverage"]["unsupported_value"] == 0 and c["coverage"]["note"] is None
    assert get_top_holdings(session, p.id, 1)[0]["name"] == "AAA Ltd."


def test_unsupported_assets_shown_by_value_but_excluded_from_weights(session, tmp_path):
    n500 = n500_file(tmp_path, [("AAA", "S1"), ("BBB", "S2")])
    p = build(session, tmp_path, {"AAA": 10, "BBB": 10, "NIFTYBEES": 10},
              prices={"AAA.NS": 300.0, "BBB.NS": 100.0, "NIFTYBEES.NS": 100.0}, sectors=n500)
    c = get_concentration(session, p.id)
    assert c["largest_stock"]["weight"] == pytest.approx(0.75)               # ETF not in the weights
    assert c["coverage"]["unsupported_value"] == 1000 and c["coverage"]["total_value"] == 5000
    assert c["coverage"]["unsupported"][0]["name"] == "NIFTYBEES" and "ETF" in c["coverage"]["unsupported"][0]["reason"]
    assert "excluded from risk metrics" in c["coverage"]["note"]
    s = get_summary(session, p.id)
    assert s["counts"] == {"stocks": 3, "funds": 0, "unsupported": 1} and s["total_value"] == 5000


def test_funds_use_k_and_thematic_funds_join_their_sector(session, tmp_path):
    n500 = n500_file(tmp_path, [("AAA", "Financial Services")])
    p = build(session, tmp_path, {"AAA": 10}, fund_units={"INF000000020": 10, "INF000000001": 10},
              prices={"AAA.NS": 50.0}, sectors=n500)
    c = get_concentration(session, p.id)
    w = {x["name"]: x["weight"] for x in c["positions"]}
    assert sorted(w.values()) == pytest.approx([500 / 3000, 1000 / 3000, 1500 / 3000])
    # AAA 1/6 (stock), thematic fund 1/3 (k=1), diversified fund 1/2 (k=30)
    assert c["hhi"] == pytest.approx((1 / 6) ** 2 + (1 / 3) ** 2 + (1 / 2) ** 2 / 30)
    sectors = {s["sector"]: s["weight"] for s in c["sectors"]}
    assert sectors["Financial Services"] == pytest.approx(0.5)               # stock + banking fund
    assert sectors["Diversified fund"] == pytest.approx(0.5)
    assert c["largest_sector"]["name"] == "Financial Services"


# ----------------------------------------------------------------------- risk

def test_risk_numbers_match_the_pure_functions(session, tmp_path):
    from app.analytics import risk as rk
    p = build(session, tmp_path, {"AAA": 10, "BBB": 10}, prices=None)
    store_benchmark(session, "NIFTY500", tri_series())
    store_benchmark(session, "NIFTY50", tri_series(seed=7))
    session.commit()
    r = get_risk(session, p.id)
    assert r["status"] == "ok" and r["coverage"]["included_share"] == pytest.approx(1.0)
    assert r["label"].startswith("Back-test") and "not your actual history" in r["label"]
    assert 0.05 < r["volatility"] < 0.6 and r["max_drawdown"] <= 0 and r["current_drawdown"] <= 0
    assert r["vol_ratio"] is not None and r["dd_ratio"] is not None and r["beta"] is not None
    assert set(r["backtest"]) == {"portfolio", "NIFTY500", "NIFTY50"}
    assert r["backtest"]["portfolio"]["values"][0] != 100.0 or len(r["backtest"]["portfolio"]["values"]) > 100
    assert r["days"] >= 240


def test_short_history_assets_are_excluded_and_coverage_reports_it(session, tmp_path):
    p = build(session, tmp_path, {"AAA": 10, "NEWCO": 10}, prices={"NEWCO.NS": 100.0})   # NEWCO: 5 days
    store_benchmark(session, "NIFTY500", tri_series())
    session.commit()
    r = get_risk(session, p.id)
    assert r["coverage"]["included_share"] < 1.0
    ex = r["coverage"]["excluded"][0]
    assert ex["name"] == "NEWCO" and "trading days" in ex["reason"] and "need 126" in ex["reason"]


def test_single_index_fund_portfolio_tracks_its_index(session, tmp_path):
    tri = tri_series()
    nav = pd.DataFrame({"date": list(tri.index), "close": (tri / 1000.0).to_numpy(),
                        "adj_close": (tri / 1000.0).to_numpy()})
    p = build(session, tmp_path, {}, fund_units={"INF000000001": 10}, mf={"100001": nav})
    store_benchmark(session, "NIFTY500", tri)
    session.commit()
    r = get_risk(session, p.id)
    assert r["vol_ratio"] == pytest.approx(1.0, abs=1e-6)
    assert r["dd_ratio"] == pytest.approx(1.0, abs=1e-6)
    assert r["beta"] == pytest.approx(1.0, abs=1e-6)


def test_risk_unavailable_before_market_data(session):
    p = create_portfolio_from_ledger(session, parse_ledger_bytes((HEADER + "2023-01-02,AAA,NSE,,BUY,1,100,0,\n").encode(), "x.csv"))
    r = get_risk(session, p.id)
    assert r["status"] == "unavailable" and "not been loaded" in r["reason"]


# ----------------------------------------------------------------- similarity

def test_funds_in_the_same_category_are_flagged_as_similar_behaviour(session, tmp_path):
    p = build(session, tmp_path, {}, fund_units={"INF000000001": 10, "INF000000002": 10})
    s = get_similarity(session, p.id)
    assert len(s["similar_pairs"]) == 1 and s["similar_pairs"][0]["reason"] == "same_category"
    assert s["similar_share"] == pytest.approx(1.0)
    assert "not underlying holdings" in s["note"] and "overlap" not in str(s).lower()
    assert s["heatmap"]["labels"] and s["avg_correlation"] is not None


def test_unrelated_funds_in_different_categories_are_not_similar(session, tmp_path):
    p = build(session, tmp_path, {}, fund_units={"INF000000001": 10, "INF000000020": 10})
    s = get_similarity(session, p.id)
    assert s["similar_pairs"] == [] and s["similar_share"] == 0.0


def test_hidden_comovement_between_big_stocks(session, tmp_path):
    base = synthetic(5)
    twin = base.copy()
    twin["close"] = twin["adj_close"] = base["close"] * 1.01          # same returns -> correlation 1
    p = build(session, tmp_path, {"AAA": 10, "BBB": 10})
    for sym, df in (("AAA", base), ("BBB", twin)):
        from app.data.prices import store_prices
        aid = session.scalars(select(m.Asset.asset_id).where(m.Asset.ticker == sym)).one()
        store_prices(session, aid, df)
    session.commit()
    s = get_similarity(session, p.id)
    assert [(c["a_name"], c["b_name"]) for c in s["comovement_pairs"]] == [("AAA", "BBB")] or \
           [(c["a_name"], c["b_name"]) for c in s["comovement_pairs"]] == [("BBB", "AAA")]


# ------------------------------------------------------------ health + flags

def _prep(session, tmp_path, stocks):
    p = build(session, tmp_path, stocks)
    store_benchmark(session, "NIFTY500", tri_series())
    session.commit()
    return p


def test_concentrated_portfolio_scores_below_diversified(session, tmp_path):
    conc = _prep(session, tmp_path, {"AAA": 90, "BBB": 1})
    div = _prep(session, tmp_path, {f"S{i:02d}": 10 for i in range(12)})
    hc, hd = get_health_score(session, conc.id), get_health_score(session, div.id)
    assert hc["total"] < hd["total"]
    assert {c["id"] for c in hc["components"]} == {"diversification", "concentration", "risk", "performance",
                                                   "fund_similarity"}
    fs = {c["id"]: c for c in hc["components"]}["fund_similarity"]
    assert fs["available"] is False and "no funds" in fs["explanation"]        # reweighted, and says so
    assert "reweighted" in hc["note"]


def test_flags_for_a_concentrated_portfolio(session, tmp_path):
    p = _prep(session, tmp_path, {"AAA": 90, "BBB": 10})
    out = get_flags(session, p.id)
    top = out["flags"][0]
    assert top["rule_id"] == "single_stock_weight" and top["severity"] == "High" and top["assets"] == ["AAA"]
    assert {"observed", "threshold", "assets", "rule_id", "severity"} <= set(top)
    assert out["count"] == len(out["flags"])


def test_health_before_market_data_does_not_crash(session):
    p = create_portfolio_from_ledger(session, parse_ledger_bytes((HEADER + "2023-01-02,AAA,NSE,,BUY,1,100,0,\n").encode(), "x.csv"))
    out = get_health_score(session, p.id)
    assert out["total"] is None and out["band"] is None
