import json

import pytest

from app.llm.insights import all_paths, input_hash, parse_insights, template_insights, validate_insights

SRC = {"health": {"score": 52.3, "band": "Needs attention"},
       "concentration": {"effective_holdings": 4.2, "largest_stock": {"asset": "STOCK_A", "weight_pct": 38.5}},
       "performance": {"measure": "XIRR", "your_pct": 12.0, "benchmark_pct": 14.5, "excess_pts": -2.5},
       "risk": {"volatility_ratio_vs_nifty500": 1.3},
       "flags": {"flags": [{"rule": "single_stock_weight", "severity": "High", "observed": 0.385, "threshold": 0.2,
                            "assets": ["STOCK_A"], "detail": "STOCK_A is 38.5% of the portfolio (threshold 20%)."}]}}


def item(**kw):
    base = {"title": "Largest stock", "detail": "STOCK_A is 38.5% of analysed value.", "severity": "high",
            "evidence_keys": ["concentration.largest_stock.weight_pct"]}
    base.update(kw)
    return base


def test_paths_include_prefixes_and_list_indices():
    p = all_paths(SRC)
    assert {"concentration", "concentration.largest_stock.weight_pct", "flags.flags.0.detail"} <= p


def test_parse_handles_code_fences_and_wrapper_objects():
    raw = "```json\n" + json.dumps([item()]) + "\n```"
    assert parse_insights(raw)[0]["title"] == "Largest stock"
    assert len(parse_insights(json.dumps({"insights": [item(), item()]}))) == 2
    with pytest.raises(ValueError):
        parse_insights("not json")
    with pytest.raises(ValueError):
        parse_insights('"just a string"')


def test_valid_items_pass_and_bad_ones_are_dropped():
    good = item()
    items = [good,
             item(detail="STOCK_A is 83.5% of analysed value."),                 # number not in the input
             item(evidence_keys=["concentration.made_up"]),                      # unknown evidence path
             item(evidence_keys=[]),                                             # no evidence
             item(severity="catastrophic"),                                      # bad severity
             item(detail="You should sell STOCK_A."),                            # advice
             item(title="Consider reducing it"),                                 # advice in title
             {"title": "x"}, "not a dict"]
    out = validate_insights(items, SRC)
    assert out == [good]


def test_severity_is_normalised_and_output_is_capped_at_five():
    out = validate_insights([item(severity="HIGH")] * 8, SRC)
    assert len(out) == 5 and out[0]["severity"] == "high"


def test_input_hash_is_stable_and_changes_with_numbers():
    a = input_hash(SRC)
    assert a == input_hash(json.loads(json.dumps(SRC)))
    changed = json.loads(json.dumps(SRC))
    changed["health"]["score"] = 53.0
    assert input_hash(changed) != a


def test_template_insights_are_valid_by_construction():
    items = template_insights(SRC)
    assert 3 <= len(items) <= 5
    assert validate_insights(items, SRC) == items
    assert items[0]["severity"] in ("high", "medium")          # most important first
    assert template_insights({}) == []
