"""Risk metrics with hand-worked inputs."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.analytics.risk import (annualised_return, beta, build_return_matrix, current_drawdown, drawdown_series,
                                growth_of_100, max_drawdown, portfolio_daily_returns, risk_ratios, sharpe,
                                to_returns, volatility)


def series(values, start="2024-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)))


def test_volatility_hand_worked():
    r = series([0.01, -0.01, 0.02, -0.02])
    # mean 0; sample variance = (2*0.0001 + 2*0.0004) / 3 = 0.001 / 3
    assert volatility(r) == pytest.approx(np.sqrt(0.001 / 3) * np.sqrt(252), abs=1e-12)
    assert volatility(series([0.01])) is None


def test_max_and_current_drawdown_hand_worked():
    r = series([0.10, -0.20, 0.05])          # V: 1.10, 0.88, 0.924 ; peak 1.10
    assert max_drawdown(r) == pytest.approx(0.88 / 1.10 - 1)        # -20%
    assert current_drawdown(r) == pytest.approx(0.924 / 1.10 - 1)   # -16%
    assert list(drawdown_series(r).round(6)) == [0.0, -0.2, -0.16]


def test_drawdown_from_a_start_that_falls_immediately():
    assert max_drawdown(series([-0.10, -0.10])) == pytest.approx(0.81 - 1)   # peak is the starting value 1


def test_drawdown_zero_when_always_rising():
    assert max_drawdown(series([0.01, 0.02, 0.03])) == 0.0


def test_growth_of_100_and_annualised_return():
    r = series([0.10, 0.10])
    assert list(growth_of_100(r).round(4)) == [110.0, 121.0]
    assert annualised_return(r) == pytest.approx(1.21 ** (252 / 2) - 1)


def test_sharpe():
    r = series([0.001, 0.002, -0.001, 0.003, 0.0005])
    expected = (annualised_return(r) - 0.065) / volatility(r)
    assert sharpe(r, 0.065) == pytest.approx(expected)
    assert sharpe(series([0.01, 0.01, 0.01]), 0.065) is None     # zero volatility


def test_beta_of_doubled_series_is_two():
    rng = np.random.default_rng(1)
    b = series(rng.normal(0, 0.01, 100))
    assert beta(2 * b, b) == pytest.approx(2.0)
    assert beta(b[:10], b[:10]) is None                          # too few common days


def test_risk_ratios_identical_series_are_one():
    rng = np.random.default_rng(2)
    b = series(rng.normal(0.0005, 0.01, 200))
    out = risk_ratios(b, b)
    assert out["vol_ratio"] == pytest.approx(1.0) and out["dd_ratio"] == pytest.approx(1.0)
    assert out["beta"] == pytest.approx(1.0)


def test_single_index_fund_tracks_its_index():
    """A portfolio of one fund whose NAV is the index (scaled) matches the index on every measure."""
    dates = pd.bdate_range("2023-06-01", "2024-06-28")
    rng = np.random.default_rng(3)
    tri = pd.Series(30000 * np.cumprod(1 + rng.normal(0.0004, 0.01, len(dates))), index=dates)
    nav = tri / 1000.0                                           # fund NAV = index / 1000
    mat, excluded = build_return_matrix({"FUND": nav}, date(2024, 6, 28))
    assert excluded == {}
    port = portfolio_daily_returns(mat, {"FUND": 1.0})
    bench = to_returns(tri)
    bench = bench[bench.index.isin(port.index)]
    out = risk_ratios(port, bench)
    assert out["vol_ratio"] == pytest.approx(1.0, abs=1e-9)
    assert out["dd_ratio"] == pytest.approx(1.0, abs=1e-9)
    assert out["beta"] == pytest.approx(1.0, abs=1e-9)


def test_build_return_matrix_excludes_short_history_and_uses_window():
    long_ = pd.Series(np.linspace(100, 130, 400), index=pd.bdate_range("2023-01-02", periods=400))
    short = pd.Series(np.linspace(50, 55, 40), index=pd.bdate_range(end="2024-06-28", periods=40))
    as_of = date(2024, 6, 28)
    mat, excluded = build_return_matrix({"L": long_, "S": short}, as_of)
    assert list(mat.columns) == ["L"]
    assert "Only 39 trading days" in excluded["S"] and "need 126" in excluded["S"]
    assert mat.index.min() >= pd.Timestamp(as_of) - pd.Timedelta(days=365)
    assert mat.index.max() <= pd.Timestamp(as_of)


def test_portfolio_return_is_weighted_sum_and_rescales_on_missing_day():
    idx = pd.bdate_range("2024-01-01", periods=3)
    df = pd.DataFrame({"A": [0.10, 0.10, np.nan], "B": [0.00, 0.20, 0.05]}, index=idx)
    out = portfolio_daily_returns(df, {"A": 0.75, "B": 0.25})
    assert list(out.round(6)) == [0.075, 0.125, 0.05]   # day 3: only B present, rescaled to weight 1
