import pytest

from app.analytics.concentration import (DIVERSIFIED_FUND, THEMATIC_OTHER, UNCLASSIFIED, effective_holdings,
                                         fund_sector, hhi, largest_known_sector, normalise, sector_breakdown)
from app.config import get_config


def test_normalise():
    assert normalise({"a": 30, "b": 70}) == {"a": 0.3, "b": 0.7}
    assert normalise({"a": 0, "b": 0}) == {"a": 0.0, "b": 0.0}


def test_hhi_and_effective_holdings_hand_worked():
    assert hhi([0.5, 0.5], []) == pytest.approx(0.5)
    assert effective_holdings(0.5) == pytest.approx(2.0)
    # one 50% stock + one 50% diversified fund (k=30): 0.25 + 0.25/30
    assert hhi([0.5], [(0.5, 30)]) == pytest.approx(0.25 + 0.25 / 30)
    # the same fund as a thematic fund (k=1) counts like a stock
    assert hhi([0.5], [(0.5, 1)]) == pytest.approx(0.5)
    assert hhi([], []) is None and effective_holdings(None) is None


def test_ten_equal_stocks_have_ten_effective_holdings():
    assert effective_holdings(hhi([0.1] * 10, [])) == pytest.approx(10.0)


def test_sector_breakdown_and_largest_known():
    b = sector_breakdown([("IT", 0.2), ("Banks", 0.1), ("IT", 0.15), (UNCLASSIFIED, 0.4), (DIVERSIFIED_FUND, 0.15)])
    assert b[0] == (UNCLASSIFIED, 0.4) and dict(b)["IT"] == pytest.approx(0.35)
    assert largest_known_sector(b)[0] == "IT"
    assert largest_known_sector([(UNCLASSIFIED, 1.0)]) is None


def test_fund_sector_keywords():
    kw = get_config()["fund_sector_keywords"]
    assert fund_sector("Alpha Banking & Financial Services Fund", kw) == "Financial Services"
    assert fund_sector("Alpha Pharma and Healthcare Fund", kw) == "Healthcare"
    assert fund_sector("Alpha Quirky Theme Fund", kw) == THEMATIC_OTHER
