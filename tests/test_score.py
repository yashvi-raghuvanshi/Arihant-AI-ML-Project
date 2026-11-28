import pytest

from app.analytics.score import compute_score, linear
from app.config import get_config

CFG = get_config()["score"]

GOOD = {"effective_holdings": 25, "avg_correlation": 0.15,
        "largest_stock": {"name": "A", "weight": 0.05}, "largest_sector": {"name": "IT", "weight": 0.20},
        "vol_ratio": 0.9, "dd_ratio": 0.9, "your_xirr": 0.20, "bench_xirr": 0.12, "similar_share": 0.0}
BAD = {"effective_holdings": 3, "avg_correlation": 0.85,
       "largest_stock": {"name": "A", "weight": 0.45}, "largest_sector": {"name": "IT", "weight": 0.70},
       "vol_ratio": 1.8, "dd_ratio": 1.8, "your_xirr": 0.02, "bench_xirr": 0.15, "similar_share": 0.8}


def test_linear_scaling_and_clipping():
    assert linear(20, 20, 5) == 1.0 and linear(5, 20, 5) == 0.0
    assert linear(12.5, 20, 5) == pytest.approx(0.5)
    assert linear(30, 20, 5) == 1.0 and linear(1, 20, 5) == 0.0          # clipped
    assert linear(0.45, 0.2, 0.7) == pytest.approx(0.5)                  # lower is better
    assert linear(0.0, 0.05, -0.05) == pytest.approx(0.5)


def test_perfect_and_worst_portfolios():
    good, bad = compute_score(GOOD, CFG), compute_score(BAD, CFG)
    assert good["total"] == 100.0 and good["band"] == "Healthy" and good["note"] is None
    assert bad["total"] == 0.0 and bad["band"] == "High risk"


def test_spec_example_concentration_text():
    inp = dict(GOOD, largest_stock={"name": "A", "weight": 0.18}, largest_sector={"name": "Financials", "weight": 0.38})
    comp = {c["id"]: c for c in compute_score(inp, CFG)["components"]}["concentration"]
    assert comp["score_100"] == pytest.approx(61.4, abs=0.05)
    assert comp["explanation"] == ("Concentration 61/100: largest stock A is 18.0% (limit 10%); "
                                   "largest sector Financials is 38.0% (limit 25%)")


def test_component_weights_sum_to_100():
    assert sum(CFG[k]["max"] for k in ("diversification", "concentration", "risk", "performance", "fund_similarity")) == 100


def test_missing_part_is_reweighted_and_explained():
    inp = dict(GOOD, your_xirr=None, bench_xirr=None, reasons={"performance": "less than 1 year of history"})
    out = compute_score(inp, CFG)
    perf = {c["id"]: c for c in out["components"]}["performance"]
    assert perf["available"] is False and perf["explanation"] == "Performance: not computed (less than 1 year of history)."
    assert out["total"] == 100.0                          # remaining parts are all perfect
    assert "Performance could not be computed" in out["note"] and "4 of 5" in out["note"]


def test_missing_subpart_reweights_inside_component():
    inp = dict(GOOD, largest_stock=None)                  # funds-only portfolio: no direct stock
    comp = {c["id"]: c for c in compute_score(inp, CFG)["components"]}["concentration"]
    assert comp["score_100"] == 100.0 and "largest stock" not in comp["explanation"]


def test_nothing_computable():
    out = compute_score({}, CFG)
    assert out["total"] is None and out["band"] is None


def test_band_edges():
    def total_for(vol):   # only the risk component, so the total equals its score
        return compute_score({"vol_ratio": vol}, CFG)
    assert total_for(1.0)["band"] == "Healthy"
    assert total_for(1.3)["total"] == 50.0 and total_for(1.3)["band"] == "Needs attention"
    assert total_for(1.35)["band"] == "High risk"


def test_concentrated_scores_below_diversified():
    conc = dict(GOOD, effective_holdings=2.5, largest_stock={"name": "A", "weight": 0.5},
                largest_sector={"name": "IT", "weight": 0.8}, avg_correlation=0.8)
    assert compute_score(conc, CFG)["total"] < compute_score(GOOD, CFG)["total"] - 30
