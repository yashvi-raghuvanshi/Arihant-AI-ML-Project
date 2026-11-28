"""Risk flags. Each flag carries rule id, observed value, threshold and the assets involved.
Thresholds come from config.yaml (risk_flags). Pure functions."""
from __future__ import annotations

from app.analytics.concentration import NOT_A_KNOWN_SECTOR

SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}
RULE_ORDER = ["single_stock_weight", "sector_weight", "similar_funds", "hidden_comovement",
              "volatility_vs_market", "current_drawdown", "data_gap", "tiny_positions"]


def _flag(rule_id, severity, title, observed, threshold, assets, detail):
    return {"rule_id": rule_id, "severity": severity, "title": title, "observed": observed,
            "threshold": threshold, "assets": list(assets), "detail": detail}


def build_flags(ctx: dict, cfg: dict) -> list[dict]:
    """ctx keys (any may be missing/None):
    positions[{name, kind, weight}], sectors[{sector, weight, members[names]}],
    similar_pairs[{a_name, b_name, reason, category, correlation}],
    comovement_pairs[{a_name, b_name, correlation}], vol_ratio, current_drawdown,
    unsupported_share, unclassified_share."""
    flags: list[dict] = []
    positions = ctx.get("positions") or []

    # Single stock weight
    th = cfg["single_stock_weight"]
    for p in positions:
        if p["kind"] == "STOCK" and p["weight"] > th["medium"]:
            high = p["weight"] > th["high"]
            thr = th["high"] if high else th["medium"]
            flags.append(_flag("single_stock_weight", "High" if high else "Medium", "Large single stock",
                               p["weight"], thr, [p["name"]],
                               f"{p['name']} is {p['weight'] * 100:.1f}% of the portfolio (threshold {thr * 100:.0f}%)."))

    # Known sector weight
    th = cfg["sector_weight"]
    for sec in ctx.get("sectors") or []:
        if sec["sector"] in NOT_A_KNOWN_SECTOR or sec["weight"] <= th["medium"]:
            continue
        high = sec["weight"] > th["high"]
        thr = th["high"] if high else th["medium"]
        flags.append(_flag("sector_weight", "High" if high else "Medium", "Large sector exposure",
                           sec["weight"], thr, sec.get("members", []),
                           f"{sec['sector']} is {sec['weight'] * 100:.1f}% of the portfolio (threshold {thr * 100:.0f}%)."))

    # Similar funds (category or return correlation), never "holding overlap"
    corr_thr = cfg["similar_fund_corr"]
    for p in ctx.get("similar_pairs") or []:
        why = (f"they are in the same category ({p['category']})" if p["reason"] == "same_category"
               else f"their daily returns are {p['correlation']:.2f} correlated")
        flags.append(_flag("similar_funds", "Medium", "Funds with similar behaviour", p.get("correlation"),
                           corr_thr, [p["a_name"], p["b_name"]],
                           f"{p['a_name']} and {p['b_name']} behave similarly: {why}."))

    # Hidden co-movement between big stocks
    cm = cfg["hidden_comovement"]
    for p in ctx.get("comovement_pairs") or []:
        flags.append(_flag("hidden_comovement", "Medium", "Stocks that move together", p["correlation"],
                           cm["min_corr"], [p["a_name"], p["b_name"]],
                           f"{p['a_name']} and {p['b_name']} are each over {cm['min_weight'] * 100:.0f}% of the "
                           f"portfolio and their daily returns are {p['correlation']:.2f} correlated."))

    # Volatility vs market
    vr = ctx.get("vol_ratio")
    if vr is not None and vr > cfg["volatility_ratio"]:
        flags.append(_flag("volatility_vs_market", "Medium", "Higher volatility than the market", vr,
                           cfg["volatility_ratio"], [],
                           f"Volatility is {vr:.2f}x Nifty 500 (threshold {cfg['volatility_ratio']:.2f}x)."))

    # Current drawdown (of the current mix, held constant over the last year)
    dd = ctx.get("current_drawdown")
    if dd is not None and dd < cfg["current_drawdown_high"]:
        flags.append(_flag("current_drawdown", "High", "Deep current drawdown", dd, cfg["current_drawdown_high"], [],
                           f"The current mix is {abs(dd) * 100:.1f}% below its one-year peak "
                           f"(threshold {abs(cfg['current_drawdown_high']) * 100:.0f}%)."))

    # Data gap
    gap = (ctx.get("unsupported_share") or 0.0) + (ctx.get("unclassified_share") or 0.0)
    if gap > cfg["data_gap_share"]:
        flags.append(_flag("data_gap", "Info", "Part of the portfolio is not fully analysed", gap,
                           cfg["data_gap_share"], [],
                           f"{gap * 100:.1f}% of value is unsupported or has no sector, so risk metrics "
                           f"cover less than the whole portfolio."))

    # Tiny positions (stretch rule)
    tp = cfg["tiny_positions"]
    tiny = [p["name"] for p in positions if p["weight"] < tp["max_weight"]]
    if len(tiny) > tp["count"]:
        flags.append(_flag("tiny_positions", "Low", "Many tiny positions", len(tiny), tp["count"], tiny,
                           f"{len(tiny)} holdings are each under {tp['max_weight'] * 100:.0f}% of the portfolio."))

    def key(f):
        obs = f["observed"] if isinstance(f["observed"], (int, float)) else 0.0
        return (SEVERITY_ORDER[f["severity"]], RULE_ORDER.index(f["rule_id"]), -abs(obs))
    return sorted(flags, key=key)
