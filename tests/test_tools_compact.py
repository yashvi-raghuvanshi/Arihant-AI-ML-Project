"""Compact tool results: percentages, no rupee amounts, as-of dates, evidence rows."""
import pytest

from app.llm.tools import (TOOL_DECLARATIONS, TOOL_NAMES, compact_concentration, compact_flags, compact_health,
                           compact_overview, compact_performance, compact_risk, compact_similarity,
                           compact_top_holdings, evidence_rows, validate_args)

RUPEE_KEYS = {"value", "total_value", "supported_value", "unsupported_value", "unclassified_value",
              "included_value", "cost", "quantity", "values"}

CONC = {"as_of": "2024-06-28", "effective_holdings": 4.23, "hhi": 0.236,
        "largest_stock": {"name": "AAA", "weight": 0.385}, "largest_sector": {"name": "S1", "weight": 0.52},
        "sectors": [{"sector": "S1", "weight": 0.52, "members": ["AAA"]}],
        "positions": [{"asset_id": "x", "name": "AAA", "kind": "STOCK", "value": 38500.0, "weight": 0.385,
                       "sector": "S1", "category": None},
                      {"asset_id": "y", "name": "BBB", "kind": "STOCK", "value": 20000.0, "weight": 0.2,
                       "sector": "S2", "category": None}],
        "coverage": {"total_value": 100000.0, "supported_value": 90000.0, "unsupported_value": 10000.0,
                     "unclassified_value": 5000.0, "unsupported": []}}
PERF = {"status": "ok", "as_of": "2024-06-28", "benchmark": "NIFTY500",
        "portfolio": {"kind": "xirr", "value": 0.1234, "reason": None},
        "benchmark_result": {"kind": "xirr", "value": 0.1, "reason": None}, "excess": 0.0234,
        "assets": [{"name": "AAA", "kind": "STOCK", "index": "NIFTY500", "yours": {"value": 0.2},
                    "benchmark_result": {"value": 0.1}, "excess": 0.1}],
        "coverage": {"included_share": 0.9, "included_value": 90000.0, "total_value": 100000.0,
                     "excluded": [{"name": "ETF1", "reason": "ETF"}]}}


def keys_anywhere(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys_anywhere(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys_anywhere(v)


def test_concentration_is_in_percent_with_no_rupee_fields():
    c = compact_concentration(CONC)
    assert c["largest_stock"] == {"asset": "AAA", "weight_pct": 38.5}
    assert c["largest_sector"] == {"sector": "S1", "weight_pct": 52.0}
    assert c["effective_holdings"] == 4.2 and c["unclassified_pct"] == 5.0 and c["unsupported_pct"] == 10.0
    assert not RUPEE_KEYS & set(keys_anywhere(c))


def test_top_holdings_has_weights_not_values():
    t = compact_top_holdings(CONC, 1)
    assert t["holdings"] == [{"asset": "AAA", "weight_pct": 38.5, "sector": "S1"}]
    assert not RUPEE_KEYS & set(keys_anywhere(t))


def test_performance_percent_points_and_no_rupees():
    p = compact_performance(PERF)
    assert (p["measure"], p["your_pct"], p["benchmark_pct"], p["excess_pts"]) == ("XIRR", 12.3, 10.0, 2.3)
    assert p["share_of_value_included_pct"] == 90.0 and p["excluded"] == [{"asset": "ETF1", "reason": "ETF"}]
    assert not RUPEE_KEYS & set(keys_anywhere(p))
    assert compact_performance({"status": "unavailable", "reason": "no data", "as_of": None})["status"] == "unavailable"


def test_overview_never_leaks_rupee_totals():
    o = compact_overview({"as_of": "2024-06-28", "total_value": 100000.0, "supported_value": 90000.0,
                          "counts": {"stocks": 3, "funds": 1, "unsupported": 1},
                          "unsupported": [{"name": "ETF1", "value": 10000.0, "reason": "ETF"}],
                          "performance": {"portfolio": {"kind": "absolute", "value": 0.05, "reason": "Under 1 year"},
                                          "benchmark": {"value": 0.04}, "excess": 0.01}})
    assert o["share_of_value_analysed_pct"] == 90.0 and o["return"]["measure"] == "absolute return"
    assert not RUPEE_KEYS & set(keys_anywhere(o))


def test_risk_health_flags_similarity_shapes():
    r = compact_risk({"status": "ok", "as_of": "2024-06-28", "label": "Back-test: x", "volatility": 0.1873,
                      "benchmark_volatility": 0.15, "vol_ratio": 1.249, "max_drawdown": -0.1234,
                      "current_drawdown": -0.05, "dd_ratio": 1.1, "beta": 0.987, "sharpe": 0.55,
                      "coverage": {"included_share": 1.0, "excluded": []}, "notes": []})
    assert r["volatility_pct"] == 18.7 and r["max_drawdown_pct"] == -12.3 and r["beta"] == 0.99
    h = compact_health({"total": 52.3, "band": "Needs attention", "as_of": "x", "note": None,
                        "components": [{"name": "Concentration", "score_100": 61.4, "explanation": "Concentration 61/100: ..."}]})
    assert h["score"] == 52.3 and h["components"][0]["name"] == "Concentration"
    assert compact_health({"total": None, "note": "nothing computable"})["status"] == "unavailable"
    f = compact_flags({"as_of": "x", "count": 1, "flags": [{"rule_id": "r", "severity": "High", "observed": 0.38512,
                                                             "threshold": 0.2, "assets": ["A"], "detail": "d"}]})
    assert f["flags"][0]["observed"] == 0.385
    s = compact_similarity({"note": "n", "avg_correlation": 0.4123, "similar_share": 1.0,
                            "similar_pairs": [{"a_name": "F1", "b_name": "F2", "reason": "same_category", "correlation": 0.3}],
                            "comovement_pairs": []})
    assert s["similar_pairs"][0]["reason"] == "same category" and s["similar_fund_share_pct"] == 100.0


def test_args_validation_drops_portfolio_id_and_clamps():
    assert validate_args("get_top_holdings", {"portfolio_id": "x", "n": 99}) == {"n": 10}
    assert validate_args("get_top_holdings", {"n": 0}) == {"n": 1}
    assert validate_args("get_top_holdings", None) == {"n": 5}
    assert validate_args("get_performance", {"benchmark": "nifty50"}) == {"benchmark": "NIFTY50"}
    assert validate_args("get_risk", {"portfolio_id": "x"}) == {}
    with pytest.raises(ValueError):
        validate_args("get_performance", {"benchmark": "SENSEX"})
    with pytest.raises(ValueError):
        validate_args("delete_everything", {})


def test_no_tool_accepts_a_portfolio_id():
    assert [d["name"] for d in TOOL_DECLARATIONS] == TOOL_NAMES and len(TOOL_NAMES) == 8
    for d in TOOL_DECLARATIONS:
        assert "portfolio_id" not in d["parameters"].get("properties", {})


def test_evidence_rows_label_list_items_and_include_as_of():
    rows = evidence_rows("get_concentration", compact_concentration(CONC))
    labels = {r["label"]: r["value"] for r in rows}
    assert labels["largest_stock > weight_pct"] == 38.5 and labels["as_of"] == "2024-06-28"
    rows = evidence_rows("get_top_holdings", compact_top_holdings(CONC, 2))
    assert {"holdings [AAA] > weight_pct", "holdings [BBB] > weight_pct"} <= {r["label"] for r in rows}
