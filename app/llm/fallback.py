"""Template answers built straight from tool results. Used when the LLM is unavailable (no key, no
network, rate limit, timeout), when its reply fails the guardrail twice, and for advice requests,
which never reach the LLM. Also routes a question to a tool by keywords."""
from __future__ import annotations

import re

ADVICE_REFUSAL = ("I can't give buy, sell or hold advice. I can show facts about this portfolio instead, "
                  "such as its concentration, risk, performance, fund similarity, health score or flags.")
OFF_TOPIC = ("I can only answer questions about this portfolio's current data: holdings, performance, risk, "
             "concentration, fund similarity, health score and flags.")
OUT_OF_SCOPE = ("I can't run what-if scenarios or forecasts. I can show how the current portfolio is built and "
                "how it behaved over the last year.")

_ADVICE = re.compile(
    r"\bshould i\b|\bwhat should i\b|\bwhich (?:stock|fund|share)s? (?:should|to) (?:i )?(?:buy|sell|hold|pick|choose)"
    r"|\b(?:recommend|suggest|advise)\b|\bgood time to\b|\bworth (?:buying|selling|holding|keeping)\b"
    r"|\b(?:buy|sell|hold|exit|dump|accumulate)\b.*\b(?:or|next|now|more)\b.*\?|\bshould (?:buy|sell|hold)\b"
    r"|\bwhat to (?:buy|sell|hold)\b|\bnext (?:buy|stock|pick)\b|\bwhich .* (?:buy|sell)\b", re.I)
_WHAT_IF = re.compile(r"\bwhat if\b|\bif (?:the )?(?:market|nifty|sensex|it)\b|\bpredict\b|\bforecast\b|\bwill (?:the )?(?:market|nifty|sensex)\b"
                      r"|\bnext (?:year|month|week)\b|\bcrash\b|\bstress test\b", re.I)

_ROUTES = [  # (pattern, tool, args) first match wins
    (r"\bnifty ?50\b(?!0)", "get_performance", {"benchmark": "NIFTY50"}),
    (r"\bcategor", "get_performance", {"benchmark": "CATEGORY"}),
    (r"\bxirr\b|\breturn|\bperform|\bcompare|\bbenchmark|\bnifty ?500\b|\bbeat|\bexcess|\bdoing\b|\bgain|\bprofit", "get_performance", {"benchmark": "NIFTY500"}),
    (r"\bhealth\b|\bscore\b|\bband\b", "get_health_score", {}),
    (r"\bflag|\bwarning|\balert|\bissue|\bproblem", "get_flags", {}),
    (r"\bsimilar|\boverlap|\bcorrelat|\bmove together|\bmoving together|\bco-?mov", "get_similarity", {}),
    (r"\bvolatil|\bdrawdown|\bbeta\b|\bsharpe\b|\brisk", "get_risk", {}),
    (r"\bconcentrat|\bsector|\blargest|\bbiggest|\bdiversif|\beffective|\bheavy|\bexposure", "get_concentration", {}),
    (r"\btop\b|\bholdings?\b|\bpositions?\b|\bweights?\b", "get_top_holdings", {"n": 5}),
    (r"\boverview|\bsummary|\bworth\b|\bvalue\b|\bhow many\b|\bportfolio\b|\bunsupported\b|\bexcluded\b", "get_overview", {}),
]
_TOP_N = re.compile(r"\btop\s+(\d{1,2})\b", re.I)


def is_advice_request(message: str) -> bool:
    return bool(_ADVICE.search(message))


def is_what_if(message: str) -> bool:
    return bool(_WHAT_IF.search(message))


def route_question(message: str) -> tuple[str, dict] | None:
    for pat, tool, args in _ROUTES:
        if re.search(pat, message, re.I):
            args = dict(args)
            if tool == "get_top_holdings":
                m = _TOP_N.search(message)
                if m:
                    args["n"] = int(m.group(1))
            return tool, args
    return None


def _p(x, suffix="%"):
    return "n/a" if x is None else f"{x:g}{suffix}"


def render(tool: str, d: dict) -> str:
    """One short, plain answer per tool, with the as-of date. Numbers come straight from `d`."""
    asof = d.get("as_of")
    when = f" (as of {asof})" if asof else ""
    if d.get("status") == "unavailable":
        return f"This is not available{when}: {d.get('reason')}."
    if tool == "get_overview":
        c, r = d.get("holding_counts") or {}, d.get("return") or {}
        text = (f"The portfolio has {c.get('stocks', 0)} stocks and {c.get('funds', 0)} funds{when}; "
                f"{_p(d.get('share_of_value_analysed_pct'))} of its value is analysed.")
        if r.get("your_pct") is not None:
            text += f" {r['measure']} is {_p(r['your_pct'])}"
            if r.get("nifty500_tri_pct") is not None:
                text += f" against {_p(r['nifty500_tri_pct'])} for the Nifty 500 TRI ({_p(r.get('excess_pts'), ' points')} difference)"
            text += "."
        if d.get("unsupported"):
            text += " Unsupported and excluded from risk metrics: " + ", ".join(u["asset"] for u in d["unsupported"]) + "."
        return text
    if tool == "get_top_holdings":
        items = "; ".join(f"{h['asset']} {_p(h['weight_pct'])}" for h in d["holdings"])
        return f"Largest holdings by weight{when}: {items}."
    if tool == "get_concentration":
        ls, lsec = d.get("largest_stock"), d.get("largest_sector")
        parts = [f"Effective number of holdings is {_p(d.get('effective_holdings'), '')}{when}."]
        if ls:
            parts.append(f"Largest stock is {ls['asset']} at {_p(ls['weight_pct'])}.")
        if lsec:
            parts.append(f"Largest sector is {lsec['sector']} at {_p(lsec['weight_pct'])}.")
        return " ".join(parts)
    if tool == "get_performance":
        text = f"{d['measure']} is {_p(d['your_pct'])}"
        if d.get("benchmark_pct") is not None:
            text += f" against {_p(d['benchmark_pct'])} for the {d['benchmark']} benchmark{when}, a difference of {_p(d.get('excess_pts'), ' points')}."
        else:
            text += f"{when}. The benchmark is not available: {d.get('benchmark_unavailable_reason')}."
        if d.get("note"):
            text += f" {d['note']}"
        return text
    if tool == "get_risk":
        text = (f"{d.get('label', '')} Volatility is {_p(d.get('volatility_pct'))}, max drawdown "
                f"{_p(d.get('max_drawdown_pct'))}, current drawdown {_p(d.get('current_drawdown_pct'))}{when}.").strip()
        if d.get("volatility_ratio_vs_nifty500") is not None:
            text += f" Volatility is {d['volatility_ratio_vs_nifty500']:g}x the Nifty 500; beta is {_p(d.get('beta'), '')}."
        return text
    if tool == "get_similarity":
        text = f"Average correlation is {_p(d.get('avg_correlation'), '')}. "
        if d.get("similar_pairs"):
            text += "Funds with similar behaviour: " + "; ".join(
                f"{p['a']} and {p['b']} ({p['reason']})" for p in d["similar_pairs"]) + ". "
        else:
            text += "No funds show similar behaviour. "
        return text + (d.get("note") or "")
    if tool == "get_health_score":
        parts = "; ".join(f"{c['explanation']}" for c in d["components"])
        return f"Health score is {d['score']} out of 100 ({d['band']}){when}. {parts}"
    if tool == "get_flags":
        if not d["flags"]:
            return f"No risk flags are raised{when}."
        return f"{d['count']} flag(s){when}: " + " ".join(f"[{f['severity']}] {f['detail']}" for f in d["flags"][:4])
    return "Done."
