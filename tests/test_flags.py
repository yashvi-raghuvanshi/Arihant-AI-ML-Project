from app.analytics.flags import build_flags
from app.config import get_config

CFG = get_config()["risk_flags"]


def ids(flags):
    return [(f["rule_id"], f["severity"]) for f in flags]


def stock(name, w):
    return {"name": name, "kind": "STOCK", "weight": w}


def test_single_stock_boundaries_and_severity():
    f = build_flags({"positions": [stock("A", 0.10), stock("B", 0.101), stock("C", 0.20), stock("D", 0.201)]}, CFG)
    assert {x["assets"][0]: x["severity"] for x in f} == {"B": "Medium", "C": "Medium", "D": "High"}  # strictly greater; exactly 10% is fine
    d = [x for x in f if x["assets"] == ["D"]][0]
    assert d["observed"] == 0.201 and d["threshold"] == 0.20 and d["rule_id"] == "single_stock_weight"
    assert d["detail"] == "D is 20.1% of the portfolio (threshold 20%)."


def test_funds_do_not_trigger_single_stock_flag():
    assert build_flags({"positions": [{"name": "F", "kind": "MF", "weight": 0.6}]}, CFG) == []


def test_sector_flag_ignores_unknown_buckets_and_grades_severity():
    sectors = [{"sector": "Unclassified", "weight": 0.5, "members": ["X"]},
               {"sector": "Diversified fund", "weight": 0.3, "members": ["F"]},
               {"sector": "IT", "weight": 0.41, "members": ["A", "B"]},
               {"sector": "Banks", "weight": 0.26, "members": ["C"]},
               {"sector": "Auto", "weight": 0.25, "members": ["D"]}]
    f = build_flags({"sectors": sectors}, CFG)
    assert ids(f) == [("sector_weight", "High"), ("sector_weight", "Medium")]
    assert f[0]["assets"] == ["A", "B"] and f[0]["threshold"] == 0.40


def test_similar_funds_wording_never_says_overlap():
    pairs = [{"a_name": "F1", "b_name": "F2", "reason": "same_category", "category": "Flexi Cap Fund", "correlation": None},
             {"a_name": "F3", "b_name": "F4", "reason": "high_correlation", "category": None, "correlation": 0.97}]
    f = build_flags({"similar_pairs": pairs}, CFG)
    assert ids(f) == [("similar_funds", "Medium")] * 2
    assert all("overlap" not in x["detail"].lower() for x in f)
    assert any("same category (Flexi Cap Fund)" in x["detail"] for x in f)


def test_comovement_volatility_drawdown_gap():
    ctx = {"comovement_pairs": [{"a_name": "A", "b_name": "B", "correlation": 0.8}],
           "vol_ratio": 1.26, "current_drawdown": -0.21, "unsupported_share": 0.06, "unclassified_share": 0.05}
    assert ids(build_flags(ctx, CFG)) == [("current_drawdown", "High"), ("hidden_comovement", "Medium"),
                                          ("volatility_vs_market", "Medium"), ("data_gap", "Info")]


def test_nothing_fires_at_the_thresholds():
    ctx = {"vol_ratio": 1.25, "current_drawdown": -0.20, "unsupported_share": 0.06, "unclassified_share": 0.04}
    assert build_flags(ctx, CFG) == []


def test_tiny_positions_needs_more_than_ten():
    ten = [stock(f"S{i}", 0.005) for i in range(10)]
    assert build_flags({"positions": ten}, CFG) == []
    eleven = ten + [stock("S10", 0.005)]
    f = build_flags({"positions": eleven}, CFG)
    assert ids(f) == [("tiny_positions", "Low")] and f[0]["observed"] == 11


def test_every_flag_has_rule_observed_threshold_assets():
    f = build_flags({"positions": [stock("A", 0.3)], "vol_ratio": 2.0}, CFG)
    for x in f:
        assert {"rule_id", "severity", "observed", "threshold", "assets", "detail", "title"} <= set(x)
