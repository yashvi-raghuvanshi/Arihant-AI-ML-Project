"""Pure parsing/mapping parts of Phase 3 (no network, no DB)."""
from datetime import date

import pandas as pd
import pytest

from app.data.benchmarks import parse_tri_csv
from app.data.errors import DataLoadError
from app.data.mapping import UNCLASSIFIED, category_benchmark, classify_stock, is_etf_symbol, load_nifty500
from app.data.navs import (category_short, category_supported, find_scheme, fund_group, parse_amfi_navall,
                           parse_mfapi_history, search_scheme_by_words)
from app.data.prices import normalise_history, yf_ticker

NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Alpha Mutual Fund

100001;INF000000001;INF000000002;Alpha Bluechip Fund - Direct Plan - Growth;54.1200;27-Nov-2026
100002;-;-;Alpha Bluechip Fund - IDCW;N.A.;27-Nov-2026

Open Ended Schemes(Debt Scheme - Liquid Fund)

Beta Mutual Fund

200001;INF000000009;-;Beta Liquid Fund - Direct Growth;1,234.5;27-Nov-2026
200002;INF000000010;-;Beta Liquid Fund - Regular Growth;1234.5;27-Nov-2026
"""


def test_parse_amfi_navall():
    t = parse_amfi_navall(NAVALL)
    assert list(t["amfi_code"]) == ["100001", "200002"]   # N.A. and comma-number rows skipped
    row = find_scheme(t, isin="INF000000002")             # second ISIN column also matches
    assert row["name"].startswith("Alpha Bluechip") and row["nav"] == pytest.approx(54.12)
    assert row["nav_date"] == date(2026, 11, 27) and row["category"] == "Equity Scheme - Large Cap Fund"
    assert find_scheme(t, amfi_code="200002")["isin_b"] is None
    assert find_scheme(t, isin="NOPE") is None


def test_parse_amfi_navall_empty_raises():
    with pytest.raises(DataLoadError):
        parse_amfi_navall("garbage\n\nmore garbage")


def test_search_scheme_by_words():
    t = parse_amfi_navall(NAVALL)
    assert search_scheme_by_words(t, ["alpha", "direct", "growth"])["amfi_code"] == "100001"
    assert search_scheme_by_words(t, ["gamma"]) is None


def test_category_helpers():
    assert category_short("Equity Scheme - Large Cap Fund") == "Large Cap Fund"
    assert category_short(None) is None
    assert category_supported("Equity Scheme - Mid Cap Fund") == (True, None)
    assert category_supported("Other Scheme - Index Funds") == (True, None)
    ok, why = category_supported("Debt Scheme - Liquid Fund")
    assert ok is False and "excluded from risk metrics" in why
    assert category_supported("Other Scheme - Other  ETFs")[0] is False
    assert category_supported(None) == (None, None)
    assert fund_group("Equity Scheme - Sectoral/Thematic") == "thematic"
    assert fund_group("Equity Scheme - Flexi Cap Fund") == "diversified"


def test_parse_mfapi_history_sorts_and_skips_bad_rows():
    payload = {"meta": {}, "data": [{"date": "03-01-2024", "nav": "12.5"}, {"date": "02-01-2024", "nav": "12.0"},
                                    {"date": "bad", "nav": "1"}, {"date": "01-01-2024", "nav": "x"}]}
    df = parse_mfapi_history(payload)
    assert list(df["date"]) == [date(2024, 1, 2), date(2024, 1, 3)]
    assert list(df["close"]) == [12.0, 12.5] and list(df["adj_close"]) == [12.0, 12.5]
    with pytest.raises(DataLoadError):
        parse_mfapi_history({"data": []})
    with pytest.raises(DataLoadError):
        parse_mfapi_history("not json")


def test_normalise_history_yfinance_style_timezone_index():
    idx = pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-03"], tz="Asia/Kolkata")
    raw = pd.DataFrame({"Close": [100.0, 101.0, 102.0], "Adj Close": [99.0, None, 101.5]}, index=idx)
    df = normalise_history(raw)
    assert list(df["date"]) == [date(2024, 1, 2), date(2024, 1, 3)]   # duplicate day: last kept
    assert list(df["close"]) == [100.0, 102.0] and list(df["adj_close"]) == [99.0, 101.5]


def test_normalise_history_without_adj_close_and_errors():
    raw = pd.DataFrame({"Close": [1.0, 2.0]}, index=pd.DatetimeIndex(["2024-01-02", "2024-01-03"]))
    assert list(normalise_history(raw)["adj_close"]) == [1.0, 2.0]
    with pytest.raises(DataLoadError):
        normalise_history(pd.DataFrame())
    with pytest.raises(DataLoadError):
        normalise_history(pd.DataFrame({"Open": [1]}, index=pd.DatetimeIndex(["2024-01-02"])))


def test_yf_ticker():
    assert yf_ticker("INFY", "NSE") == "INFY.NS"
    assert yf_ticker("500325", "BSE") == "500325.BO"
    assert yf_ticker("TCS", None) == "TCS.NS"


# ------------------------------------------------------------------- TRI csv

def test_parse_tri_csv_niftyindices_style(tmp_path):
    p = tmp_path / "NIFTY50.csv"
    p.write_text('Index Name,Date,Total Returns Index\n'
                 'NIFTY 50,"03 Jan 2024","30,100.50"\nNIFTY 50,"02 Jan 2024","30,000.00"\n'
                 'NIFTY 50,"bad","1"\n', encoding="utf-8")
    s = parse_tri_csv(p)
    assert list(s.index) == [date(2024, 1, 2), date(2024, 1, 3)]
    assert list(s.values) == [30000.0, 30100.5]


def test_parse_tri_csv_other_formats_and_errors(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("Date,TRI\n2024-01-02,100\n2024-01-03,101\n")
    assert len(parse_tri_csv(p)) == 2
    p.write_text("Date,Something\n2024-01-02,100\n")
    with pytest.raises(DataLoadError):
        parse_tri_csv(p)
    p.write_text("Date,TRI\nnope,nope\n")
    with pytest.raises(DataLoadError):
        parse_tri_csv(p)
    with pytest.raises(DataLoadError):
        parse_tri_csv(tmp_path / "missing.csv")


# ------------------------------------------------------------ mapping / sectors

def test_nifty500_classification_and_unclassified(tmp_path):
    p = tmp_path / "ind_nifty500list.csv"
    p.write_text("Company Name,Industry,Symbol,Series,ISIN Code\n"
                 "Infosys Ltd.,Information Technology,INFY,EQ,INE009A01021\n"
                 "HDFC Bank Ltd.,Financial Services,HDFCBANK,EQ,INE040A01034\n")
    n = load_nifty500(p)
    assert classify_stock("INFY", None, n) == ("Infosys Ltd.", "Information Technology")
    assert classify_stock("500209", "INE009A01021", n)[1] == "Information Technology"   # BSE code via ISIN
    assert classify_stock("ZZZ", None, n) == (None, UNCLASSIFIED)
    assert classify_stock("INFY", None, None) == (None, UNCLASSIFIED)                  # list not loaded


def test_nifty500_bad_file(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n1,2\n")
    with pytest.raises(DataLoadError):
        load_nifty500(p)


def test_etf_heuristic():
    for sym in ("NIFTYBEES", "GOLDBEES", "SETFNIF50", "ICICINXT50ETF"):
        assert is_etf_symbol(sym)
    for sym in ("INFY", "TCS", "BEL", "M&M", None):
        assert not is_etf_symbol(sym)


def test_category_benchmark_mapping_and_fallback():
    assert category_benchmark("Mid Cap Fund") == "NIFTY MIDCAP 150"
    assert category_benchmark("Some New Category") == "NIFTY500"
    assert category_benchmark(None) == "NIFTY500"
