"""Health score (0-100). Each part scales linearly between a good and a bad value, clipped.
Explanations are built from templates here. The LLM never writes them. Pure functions."""
from __future__ import annotations

COMPONENT_NAMES = {"diversification": "Diversification", "concentration": "Concentration",
                   "risk": "Risk", "performance": "Performance", "fund_similarity": "Fund similarity"}
_ORDER = ["diversification", "concentration", "risk", "performance", "fund_similarity"]


def linear(value: float, good: float, bad: float) -> float:
    """1.0 at the good value, 0.0 at the bad value, linear in between, clipped to [0, 1]."""
    return max(0.0, min(1.0, (value - bad) / (good - bad)))


def _blend(parts: list[tuple[float | None, float, float, float]]) -> float | None:
    """Weighted mean of linear scores over the parts that are available (weights renormalised)."""
    live = [(linear(v, g, b), w) for v, g, b, w in parts if v is not None]
    if not live:
        return None
    return sum(s * w for s, w in live) / sum(w for _, w in live)


def _pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f}%"


def band(total: float, bands: dict) -> str:
    if total >= bands["healthy"]:
        return "Healthy"
    return "Needs attention" if total >= bands["needs_attention"] else "High risk"


def compute_score(inp: dict, cfg: dict) -> dict:
    """inp keys (any may be None): effective_holdings, avg_correlation, largest_stock{name,weight},
    largest_sector{name,weight}, vol_ratio, dd_ratio, your_xirr, bench_xirr, similar_share,
    reasons{component_id: why unavailable}. Returns a JSON-ready dict."""
    reasons = inp.get("reasons") or {}
    comps: dict[str, dict] = {}

    def add(cid, score01, body, inputs):
        mx = cfg[cid]["max"]
        ok = score01 is not None
        comps[cid] = {
            "id": cid, "name": COMPONENT_NAMES[cid], "max_points": mx, "available": ok,
            "score_100": round(score01 * 100, 1) if ok else None,
            "points": round(score01 * mx, 2) if ok else None,
            "explanation": (f"{COMPONENT_NAMES[cid]} {round(score01 * 100)}/100: {body}" if ok
                            else f"{COMPONENT_NAMES[cid]}: not computed ({reasons.get(cid, 'not enough data')})."),
            "inputs": inputs,
        }

    # Diversification: 60% effective holdings, 40% average correlation
    c = cfg["diversification"]
    eff, corr = inp.get("effective_holdings"), inp.get("avg_correlation")
    s = _blend([(eff, *c["effective_holdings"], c["split"][0]), (corr, *c["avg_correlation"], c["split"][1])])
    bits = []
    if eff is not None:
        bits.append(f"effective holdings is {eff:.1f} (target {c['effective_holdings'][0]} or more)")
    if corr is not None:
        bits.append(f"average correlation is {corr:.2f} (limit {c['avg_correlation'][0]:.2f})")
    add("diversification", s, "; ".join(bits), {"effective_holdings": eff, "avg_correlation": corr})

    # Concentration: 50% largest stock, 50% largest sector
    c = cfg["concentration"]
    ls, lsec = inp.get("largest_stock"), inp.get("largest_sector")
    s = _blend([(ls["weight"] if ls else None, *c["largest_stock"], c["split"][0]),
                (lsec["weight"] if lsec else None, *c["largest_sector"], c["split"][1])])
    bits = []
    if ls:
        bits.append(f"largest stock {ls['name']} is {_pct(ls['weight'])} (limit {_pct(c['largest_stock'][0], 0)})")
    if lsec:
        bits.append(f"largest sector {lsec['name']} is {_pct(lsec['weight'])} (limit {_pct(c['largest_sector'][0], 0)})")
    add("concentration", s, "; ".join(bits), {"largest_stock": ls, "largest_sector": lsec})

    # Risk: 50% volatility ratio, 50% drawdown ratio (both vs Nifty 500)
    c = cfg["risk"]
    vr, dr = inp.get("vol_ratio"), inp.get("dd_ratio")
    s = _blend([(vr, *c["vol_ratio"], c["split"][0]), (dr, *c["drawdown_ratio"], c["split"][1])])
    bits = []
    if vr is not None:
        bits.append(f"volatility is {vr:.2f}x Nifty 500 (limit {c['vol_ratio'][0]:.2f}x)")
    if dr is not None:
        bits.append(f"max drawdown is {dr:.2f}x Nifty 500 (limit {c['drawdown_ratio'][0]:.2f}x)")
    add("risk", s, "; ".join(bits), {"vol_ratio": vr, "dd_ratio": dr})

    # Performance: excess XIRR over Nifty 500 TRI
    c = cfg["performance"]
    y, b = inp.get("your_xirr"), inp.get("bench_xirr")
    excess = (y - b) if (y is not None and b is not None) else None
    s = _blend([(excess, *c["excess_xirr"], 1.0)])
    body = ("" if excess is None else
            f"XIRR is {_pct(y)} vs Nifty 500 TRI {_pct(b)} ({excess * 100:+.1f} points; target {c['excess_xirr'][0] * 100:+.0f})")
    add("performance", s, body, {"your_xirr": y, "bench_xirr": b, "excess_xirr": excess})

    # Fund similarity: share of fund value in similar pairs
    c = cfg["fund_similarity"]
    sh = inp.get("similar_share")
    s = _blend([(sh, *c["similar_share"], 1.0)])
    body = "" if sh is None else (
        f"{_pct(sh)} of fund value is in funds with similar behaviour (limit {_pct(c['similar_share'][0], 0)})")
    add("fund_similarity", s, body, {"similar_share": sh})

    live = [comps[k] for k in _ORDER if comps[k]["available"]]
    missing = [comps[k] for k in _ORDER if not comps[k]["available"]]
    total = None
    if live:
        total = round(sum(x["points"] for x in live) / sum(x["max_points"] for x in live) * 100, 1)
    note = None
    if missing:
        names = ", ".join(x["name"] for x in missing)
        note = (f"{names} could not be computed, so the score is based on the other "
                f"{len(live)} of 5 parts, reweighted.")
    return {"total": total, "band": band(total, cfg["bands"]) if total is not None else None,
            "components": [comps[k] for k in _ORDER], "note": note}
