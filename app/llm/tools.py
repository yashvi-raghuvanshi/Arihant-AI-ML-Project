"""The eight tools the LLM may call. None takes a portfolio_id: the backend injects it.

Each tool returns a COMPACT dict: percentages (not fractions), rounded numbers, no rupee amounts,
as-of date included. The compact_* functions are pure; ToolRunner is the thin DB glue."""
from __future__ import annotations

from typing import Callable

TOOL_NAMES = ["get_overview", "get_top_holdings", "get_performance", "get_risk", "get_concentration",
              "get_similarity", "get_health_score", "get_flags"]

TOOL_DECLARATIONS = [
    {"name": "get_overview", "description": "Portfolio overview: holding counts, share of value analysed, unsupported assets, overall return vs Nifty 500 TRI.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_top_holdings", "description": "Largest holdings by weight (percent of supported value).",
     "parameters": {"type": "OBJECT", "properties": {"n": {"type": "INTEGER", "description": "How many holdings, 1 to 10"}}}},
    {"name": "get_performance", "description": "XIRR (or absolute return under one year) of the portfolio and of each fund/stock versus an index total return index. Excess = yours minus the index.",
     "parameters": {"type": "OBJECT", "properties": {"benchmark": {"type": "STRING", "enum": ["NIFTY50", "NIFTY500", "CATEGORY"]}}}},
    {"name": "get_risk", "description": "Volatility, max drawdown, current drawdown, beta, Sharpe from a back-test of the current mix held constant over the last year.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_concentration", "description": "Effective number of holdings, largest stock, largest sector, sector weights.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_similarity", "description": "Average correlation, funds with similar behaviour (same category or highly correlated returns, not underlying holdings), stocks that move together.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_health_score", "description": "Health score 0-100, band, and a templated explanation for each of the five parts.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "get_flags", "description": "Risk flags with rule, severity, observed value, threshold and assets involved.",
     "parameters": {"type": "OBJECT", "properties": {}}},
]

BENCHMARKS = ("NIFTY50", "NIFTY500", "CATEGORY")


def validate_args(name: str, args: dict | None) -> dict:
    """Keep only known parameters (portfolio_id and anything else is dropped). ValueError if invalid."""
    if name not in TOOL_NAMES:
        raise ValueError(f"unknown tool {name}")
    args = dict(args or {})
    if name == "get_top_holdings":
        try:
            n = int(args.get("n", 5))
        except (TypeError, ValueError):
            raise ValueError("n must be an integer from 1 to 10") from None
        return {"n": max(1, min(10, n))}
    if name == "get_performance":
        b = str(args.get("benchmark", "NIFTY500")).upper()
        if b not in BENCHMARKS:
            raise ValueError("benchmark must be NIFTY50, NIFTY500 or CATEGORY")
        return {"benchmark": b}
    return {}


def _pct(x, d=1):
    return None if x is None else round(float(x) * 100, d)


def _r(x, d=2):
    return None if x is None else round(float(x), d)


def _unavailable(as_of, reason):
    return {"status": "unavailable", "as_of": as_of, "reason": reason or "not available"}


# ----------------------------------------------------------- compact builders

def compact_overview(summary: dict) -> dict:
    perf = summary.get("performance") or {}
    mine, bench = perf.get("portfolio"), perf.get("benchmark")
    total, supported = summary.get("total_value") or 0, summary.get("supported_value") or 0
    out = {"as_of": summary.get("as_of"), "holding_counts": summary.get("counts"),
           "share_of_value_analysed_pct": _pct(supported / total) if total else None,
           "unsupported": [{"asset": u["name"], "reason": u["reason"]} for u in summary.get("unsupported", [])]}
    if mine and mine.get("value") is not None:
        out["return"] = {"measure": "XIRR" if mine["kind"] == "xirr" else "absolute return",
                         "your_pct": _pct(mine["value"]),
                         "nifty500_tri_pct": _pct(bench["value"]) if bench and bench.get("value") is not None else None,
                         "excess_pts": _pct(perf.get("excess")), "note": mine.get("reason")}
    else:
        out["return"] = {"status": "unavailable", "reason": (mine or {}).get("reason") or perf.get("reason")}
    return out


def compact_top_holdings(conc: dict, n: int) -> dict:
    return {"as_of": conc.get("as_of"),
            "holdings": [{"asset": p["name"], "weight_pct": _pct(p["weight"]), "sector": p["sector"]}
                         for p in (conc.get("positions") or [])[:n]],
            "note": "Weights are percent of supported (analysed) value."}


def compact_concentration(conc: dict) -> dict:
    cov = conc.get("coverage") or {}
    total = cov.get("total_value") or 0
    ls, lsec = conc.get("largest_stock"), conc.get("largest_sector")
    return {"as_of": conc.get("as_of"), "effective_holdings": _r(conc.get("effective_holdings"), 1),
            "largest_stock": {"asset": ls["name"], "weight_pct": _pct(ls["weight"])} if ls else None,
            "largest_sector": {"sector": lsec["name"], "weight_pct": _pct(lsec["weight"])} if lsec else None,
            "sectors": [{"sector": s["sector"], "weight_pct": _pct(s["weight"])} for s in (conc.get("sectors") or [])[:6]],
            "unclassified_pct": _pct(cov["unclassified_value"] / total) if total else None,
            "unsupported_pct": _pct(cov["unsupported_value"] / total) if total else None}


def compact_performance(perf: dict) -> dict:
    if perf.get("status") != "ok":
        return _unavailable(perf.get("as_of"), perf.get("reason"))
    mine, bench = perf["portfolio"], perf["benchmark_result"]
    cov = perf.get("coverage") or {}
    return {"as_of": perf["as_of"], "benchmark": perf["benchmark"],
            "measure": "XIRR" if mine["kind"] == "xirr" else "absolute return",
            "your_pct": _pct(mine.get("value")), "benchmark_pct": _pct(bench.get("value")),
            "excess_pts": _pct(perf.get("excess")),
            "note": mine.get("reason") or bench.get("reason"),
            "benchmark_unavailable_reason": bench.get("reason") if bench["kind"] == "unavailable" else None,
            "assets": [{"asset": a["name"], "your_pct": _pct(a["yours"].get("value")),
                        "benchmark_pct": _pct(a["benchmark_result"].get("value")),
                        "excess_pts": _pct(a.get("excess")), "index": a["index"]} for a in perf.get("assets", [])],
            "share_of_value_included_pct": _pct(cov.get("included_share")),
            "excluded": [{"asset": e["name"], "reason": e["reason"]} for e in cov.get("excluded", [])]}


def compact_risk(risk: dict) -> dict:
    if risk.get("status") != "ok":
        return _unavailable(risk.get("as_of"), risk.get("reason"))
    cov = risk.get("coverage") or {}
    return {"as_of": risk["as_of"], "label": risk["label"],
            "volatility_pct": _pct(risk.get("volatility")), "nifty500_volatility_pct": _pct(risk.get("benchmark_volatility")),
            "volatility_ratio_vs_nifty500": _r(risk.get("vol_ratio")),
            "max_drawdown_pct": _pct(risk.get("max_drawdown")), "current_drawdown_pct": _pct(risk.get("current_drawdown")),
            "drawdown_ratio_vs_nifty500": _r(risk.get("dd_ratio")),
            "beta": _r(risk.get("beta")), "sharpe": _r(risk.get("sharpe")),
            "share_of_value_covered_pct": _pct(cov.get("included_share")),
            "excluded": [{"asset": e["name"], "reason": e["reason"]} for e in cov.get("excluded", [])],
            "notes": risk.get("notes") or []}


def compact_similarity(simi: dict) -> dict:
    out = {"note": simi.get("note"), "avg_correlation": _r(simi.get("avg_correlation")),
           "similar_fund_share_pct": _pct(simi.get("similar_share")),
           "similar_pairs": [{"a": p["a_name"], "b": p["b_name"],
                              "reason": "same category" if p["reason"] == "same_category" else "highly correlated returns",
                              "correlation": _r(p.get("correlation"))} for p in simi.get("similar_pairs", [])],
           "stocks_moving_together": [{"a": p["a_name"], "b": p["b_name"], "correlation": _r(p["correlation"])}
                                      for p in simi.get("comovement_pairs", [])]}
    if simi.get("status") == "unavailable":
        out["status"], out["reason"] = "unavailable", simi.get("reason")
    return out


def compact_health(h: dict) -> dict:
    if h.get("total") is None:
        return {"status": "unavailable", "reason": h.get("note") or "score could not be computed", "as_of": h.get("as_of")}
    return {"as_of": h.get("as_of"), "score": h["total"], "score_scale_max": 100, "band": h["band"],
            "components": [{"name": c["name"], "score_100": c["score_100"], "explanation": c["explanation"]}
                           for c in h["components"]], "note": h.get("note")}


def compact_flags(f: dict) -> dict:
    return {"as_of": f.get("as_of"), "count": f.get("count"),
            "flags": [{"rule": x["rule_id"], "severity": x["severity"],
                       "observed": round(x["observed"], 3) if isinstance(x["observed"], (int, float)) else x["observed"],
                       "threshold": x["threshold"], "assets": x["assets"], "detail": x["detail"]}
                      for x in (f.get("flags") or [])[:8]]}


# ------------------------------------------------------------------ DB runner

class ToolRunner:
    """Calls the existing services for one portfolio and returns compact dicts (real names;
    the chat engine aliases them before the LLM sees them)."""

    def __init__(self, session, portfolio_id: str):
        self.session, self.pid = session, portfolio_id

    def __call__(self, name: str, args: dict | None) -> dict:
        from app.services.health import get_flags, get_health_score
        from app.services.metrics import get_concentration, get_risk, get_similarity, get_summary
        from app.services.performance import get_performance
        args = validate_args(name, args)
        s, pid = self.session, self.pid
        if name == "get_overview":
            return compact_overview(get_summary(s, pid))
        if name == "get_top_holdings":
            return compact_top_holdings(get_concentration(s, pid), args["n"])
        if name == "get_performance":
            return compact_performance(get_performance(s, pid, args["benchmark"]))
        if name == "get_risk":
            return compact_risk(get_risk(s, pid))
        if name == "get_concentration":
            return compact_concentration(get_concentration(s, pid))
        if name == "get_similarity":
            return compact_similarity(get_similarity(s, pid))
        if name == "get_health_score":
            return compact_health(get_health_score(s, pid))
        return compact_flags(get_flags(s, pid))


# ------------------------------------------------------------- evidence table

_LABEL_KEYS = ("asset", "sector", "name", "rule", "a", "benchmark")


def evidence_rows(tool: str, data, limit: int = 30) -> list[dict]:
    """Flatten a tool result into 'Source numbers' rows: {tool, label, value}. Shown under every answer."""
    rows: list[dict] = []

    def walk(obj, path):
        if len(rows) >= limit:
            return
        if isinstance(obj, bool) or obj is None:
            return
        if isinstance(obj, (int, float)):
            rows.append({"tool": tool, "label": path, "value": obj})
        elif isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, f"{path} > {k}" if path else k)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                tag = next((str(v[k]) for k in _LABEL_KEYS if isinstance(v, dict) and k in v), str(i + 1))
                walk(v, f"{path} [{tag}]")
        elif isinstance(obj, str) and path.endswith("as_of"):
            rows.append({"tool": tool, "label": path, "value": obj})

    walk(data, "")
    return rows
