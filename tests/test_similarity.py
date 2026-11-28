import numpy as np
import pandas as pd
import pytest

from app.analytics.similarity import (comovement_pairs, correlation_matrix, similar_fund_pairs, similar_share,
                                      weighted_avg_correlation)


@pytest.fixture
def returns():
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2023-07-03", periods=250)
    a = rng.normal(0, 0.01, 250)
    return pd.DataFrame({"A": a, "B": a + rng.normal(0, 0.0005, 250),   # B moves with A
                         "C": rng.normal(0, 0.01, 250)}, index=idx)     # C is independent


def test_correlation_matrix_shape_and_values(returns):
    c = correlation_matrix(returns)
    assert c.loc["A", "B"] > 0.99 and abs(c.loc["A", "C"]) < 0.25
    assert correlation_matrix(pd.DataFrame()).empty


def test_weighted_avg_correlation_hand_worked():
    c = pd.DataFrame([[1, 0.8, 0.2], [0.8, 1, 0.4], [0.2, 0.4, 1]], columns=list("ABC"), index=list("ABC"))
    w = {"A": 0.5, "B": 0.3, "C": 0.2}
    num = 0.5 * 0.3 * 0.8 + 0.5 * 0.2 * 0.2 + 0.3 * 0.2 * 0.4
    den = 0.5 * 0.3 + 0.5 * 0.2 + 0.3 * 0.2
    assert weighted_avg_correlation(c, w) == pytest.approx(num / den)
    assert weighted_avg_correlation(c.loc[["A"], ["A"]], {"A": 1.0}) is None


def test_similar_fund_pairs_by_category_and_correlation(returns):
    c = correlation_matrix(returns)
    cats = {"A": "Flexi Cap Fund", "B": "Mid Cap Fund", "C": "Flexi Cap Fund"}
    pairs = similar_fund_pairs(["A", "B", "C"], cats, c)
    kinds = {(p["a"], p["b"]): p["reason"] for p in pairs}
    assert kinds == {("A", "B"): "high_correlation", ("A", "C"): "same_category"}


def test_similar_share():
    pairs = [{"a": "A", "b": "B"}]
    assert similar_share(pairs, {"A": 30.0, "B": 30.0, "C": 40.0}) == pytest.approx(0.6)
    assert similar_share([], {"A": 1.0}) == 0.0
    assert similar_share([], {}) is None


def test_comovement_pairs_need_weight_and_correlation(returns):
    c = correlation_matrix(returns)
    assert [(p["a"], p["b"]) for p in comovement_pairs(c, {"A": 0.3, "B": 0.2, "C": 0.5})] == [("A", "B")]
    assert comovement_pairs(c, {"A": 0.3, "B": 0.04, "C": 0.5}) == []      # B under the 5% bar
