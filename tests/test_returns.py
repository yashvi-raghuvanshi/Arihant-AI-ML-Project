"""XIRR and benchmark returns. Reference values were computed independently by plain bisection on
the XIRR equation (actual/365). Cross-check any of them in Excel/Sheets with =XIRR(values, dates)."""
from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from app.analytics.returns import (CashFlow, absolute_return, benchmark_return, cagr, compute_return,
                                   excess_return, ledger_cashflows, tri_on_or_before, xirr)

D = date


def test_xirr_exactly_one_year_is_ten_percent():
    assert xirr([(D(2023, 1, 1), -1000), (D(2024, 1, 1), 1100)]) == pytest.approx(0.10, abs=1e-9)


def test_xirr_hand_worked_three_flows():
    flows = [(D(2023, 1, 1), -1000), (D(2023, 7, 1), -500), (D(2024, 1, 1), 1700)]
    assert xirr(flows) == pytest.approx(0.1609358, abs=1e-4 / 100)   # within 0.01 pp


def test_xirr_hand_worked_four_flows_with_interim_inflow():
    flows = [(D(2022, 1, 10), -1000), (D(2022, 4, 10), -1000), (D(2022, 12, 31), 400), (D(2024, 2, 29), 2300)]
    assert xirr(flows) == pytest.approx(0.1784414, abs=1e-4 / 100)


def test_xirr_negative_return_and_input_order_irrelevant():
    flows = [(D(2024, 1, 1), 900), (D(2023, 1, 1), -1000)]
    assert xirr(flows) == pytest.approx(-0.10, abs=1e-9)


def test_xirr_none_without_sign_change():
    assert xirr([(D(2023, 1, 1), -1000), (D(2023, 6, 1), -500)]) is None
    assert xirr([(D(2023, 1, 1), 1000), (D(2023, 6, 1), 500)]) is None
    assert xirr([(D(2023, 1, 1), -1000)]) is None
    assert xirr([]) is None


def test_xirr_ignores_zero_flows_and_accepts_cashflow_objects():
    flows = [CashFlow(D(2023, 1, 1), -1000), CashFlow(D(2023, 6, 1), 0), CashFlow(D(2024, 1, 1), 1100)]
    assert xirr(flows) == pytest.approx(0.10, abs=1e-9)


def test_cagr():
    assert cagr(100, 121, 730) == pytest.approx(0.10, abs=1e-9)
    assert cagr(0, 121, 730) is None and cagr(100, 121, 0) is None


def test_absolute_return():
    flows = [CashFlow(D(2024, 1, 1), -1000), CashFlow(D(2024, 3, 1), -1000), CashFlow(D(2024, 4, 1), 200)]
    assert absolute_return(flows, 2000) == pytest.approx((2000 + 200 - 2000) / 2000)
    assert absolute_return([CashFlow(D(2024, 1, 1), 100)], 50) is None


def test_ledger_cashflow_signs_and_charges():
    t = lambda d, typ, amt, ch=0.0: SimpleNamespace(txn_date=d, txn_type=typ, amount=amt, charges=ch)
    flows = ledger_cashflows([
        t(D(2024, 1, 1), "BUY", 1000, 20),      # -1020
        t(D(2024, 2, 1), "BONUS", 0),           # no cash
        t(D(2024, 3, 1), "SPLIT", 0),           # no cash
        t(D(2024, 4, 1), "DIVIDEND", 50, 5),    # +45 (TDS taken)
        t(D(2024, 5, 1), "SELL", 600, 10),      # +590
    ])
    assert [(f.date.month, f.amount) for f in flows] == [(1, -1020), (4, 45), (5, 590)]


# ---------------------------------------------------------------- compute_return

def test_compute_return_under_one_year_is_absolute():
    flows = [CashFlow(D(2024, 1, 1), -1000)]
    r = compute_return(flows, 1100, D(2024, 10, 28))   # 301 days
    assert r.kind == "absolute" and r.value == pytest.approx(0.10) and "Under 1 year" in r.reason


def test_compute_return_exactly_365_days_uses_xirr():
    r = compute_return([CashFlow(D(2023, 1, 1), -1000)], 1100, D(2024, 1, 1))
    assert r.kind == "xirr" and r.value == pytest.approx(0.10, abs=1e-9) and r.days == 365


def test_compute_return_no_purchases():
    r = compute_return([CashFlow(D(2023, 1, 1), 100)], 0, D(2024, 1, 1))
    assert r.kind == "unavailable" and r.reason == "No purchases in the ledger."


def test_compute_return_fully_sold_portfolio():
    flows = [CashFlow(D(2022, 1, 1), -1000), CashFlow(D(2023, 1, 1), 1210)]
    r = compute_return(flows, 0, D(2024, 1, 1))        # nothing left; terminal value 0
    assert r.kind == "xirr" and r.value == pytest.approx(0.21, abs=1e-9)


# ------------------------------------------------------------ benchmark mimic

def daily_index(start, end, growth, base=100.0):
    days = (end - start).days
    return pd.Series({start + timedelta(i): base * (1 + growth) ** (i / 365) for i in range(days + 1)})


def test_tri_on_or_before_uses_previous_close_over_weekend():
    s = pd.Series({D(2024, 1, 5): 100.0, D(2024, 1, 8): 102.0})
    assert tri_on_or_before(s, D(2024, 1, 7)) == (D(2024, 1, 5), 100.0)
    assert tri_on_or_before(s, D(2024, 1, 4)) is None


def test_benchmark_xirr_equals_index_growth_for_any_cashflows():
    tri = daily_index(D(2021, 12, 1), D(2024, 7, 31), 0.10)
    flows = [CashFlow(D(2022, 3, 15), -1000), CashFlow(D(2022, 9, 10), -2000), CashFlow(D(2023, 6, 1), 500)]
    res = benchmark_return({"A": flows}, {"A": tri}, D(2024, 6, 30))
    assert res.kind == "xirr" and res.value == pytest.approx(0.10, abs=1e-6)


def test_excess_is_zero_when_you_match_the_index():
    tri = daily_index(D(2021, 12, 1), D(2024, 7, 31), 0.10)
    flows = [CashFlow(D(2022, 3, 15), -1000), CashFlow(D(2022, 9, 10), -2000)]
    as_of = D(2024, 6, 30)
    index_value = sum(-f.amount * tri[as_of] / tri[f.date] for f in flows)
    yours = compute_return(flows, index_value, as_of)
    bench = benchmark_return({"A": flows}, {"A": tri}, as_of)
    assert excess_return(yours, bench) == pytest.approx(0.0, abs=1e-6)


def test_excess_positive_when_you_beat_the_index():
    tri = daily_index(D(2022, 1, 1), D(2024, 1, 1), 0.10)
    flows = [CashFlow(D(2022, 1, 1), -1000)]
    yours = compute_return(flows, 1500, D(2024, 1, 1))
    bench = benchmark_return({"A": flows}, {"A": tri}, D(2024, 1, 1))
    assert excess_return(yours, bench) > 0.05


def test_benchmark_unavailable_when_index_starts_late():
    tri = daily_index(D(2023, 1, 1), D(2024, 6, 30), 0.10)
    res = benchmark_return({"A": [CashFlow(D(2022, 1, 1), -1000)]}, {"A": tri}, D(2024, 6, 30))
    assert res.kind == "unavailable" and "starts after your first cash flow (2022-01-01)" in res.reason


def test_benchmark_unavailable_without_index_data():
    res = benchmark_return({"A": [CashFlow(D(2022, 1, 1), -1000)]}, {"A": pd.Series(dtype=float)}, D(2024, 1, 1))
    assert res.kind == "unavailable"


def test_blended_category_benchmark():
    t10 = daily_index(D(2023, 1, 1), D(2024, 1, 1), 0.10)
    t20 = daily_index(D(2023, 1, 1), D(2024, 1, 1), 0.20)
    flows = {"A": [CashFlow(D(2023, 1, 1), -1000)], "B": [CashFlow(D(2023, 1, 1), -1000)]}
    res = benchmark_return(flows, {"A": t10, "B": t20}, D(2024, 1, 1))
    assert res.kind == "xirr" and res.value == pytest.approx(2300 / 2000 - 1, abs=1e-9)


def test_stale_index_adds_a_note():
    tri = daily_index(D(2022, 1, 1), D(2024, 1, 1), 0.10)
    res = benchmark_return({"A": [CashFlow(D(2022, 1, 1), -1000)]}, {"A": tri}, D(2024, 3, 1))
    assert res.kind == "xirr" and "Index data ends on 2024-01-01" in res.reason


def test_benchmark_under_one_year_compares_absolute_returns():
    tri = daily_index(D(2024, 1, 1), D(2024, 6, 30), 0.10)
    flows = [CashFlow(D(2024, 1, 1), -1000)]
    bench = benchmark_return({"A": flows}, {"A": tri}, D(2024, 6, 30))
    yours = compute_return(flows, 1080, D(2024, 6, 30))
    assert bench.kind == yours.kind == "absolute"
    assert excess_return(yours, bench) is not None


def test_excess_none_when_measures_differ():
    a = compute_return([CashFlow(D(2023, 1, 1), -1000)], 1100, D(2024, 1, 1))      # xirr
    b = compute_return([CashFlow(D(2024, 1, 1), -1000)], 1050, D(2024, 3, 1))      # absolute
    assert excess_return(a, b) is None
