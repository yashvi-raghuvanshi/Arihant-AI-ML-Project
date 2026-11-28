"""Health score and flags. Built from the cached concentration / risk / similarity / performance
results; nothing here is cached itself, so it can never disagree with them. All wording comes from
templates in analytics/score.py and analytics/flags.py."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.analytics.flags import build_flags
from app.analytics.score import compute_score
from app.config import get_config
from app.services.metrics import BACKTEST_LABEL, get_concentration, get_risk, get_similarity
from app.services.performance import get_performance


def _inputs(session: Session, portfolio_id: str):
    return (get_concentration(session, portfolio_id), get_risk(session, portfolio_id),
            get_similarity(session, portfolio_id), get_performance(session, portfolio_id, "NIFTY500"))


def get_health_score(session: Session, portfolio_id: str) -> dict:
    conc, risk, simi, perf = _inputs(session, portfolio_id)
    reasons = {}
    if conc["effective_holdings"] is None:
        reasons["diversification"] = "no supported holdings"
    if risk.get("vol_ratio") is None and risk.get("dd_ratio") is None:
        reasons["risk"] = risk.get("reason") or "; ".join(risk.get("notes") or []) or "not enough price history"
    yours, bench = perf.get("portfolio"), perf.get("benchmark_result")
    your_x = yours["value"] if yours and yours["kind"] == "xirr" else None
    bench_x = bench["value"] if bench and bench["kind"] == "xirr" else None
    if your_x is None or bench_x is None:
        if yours and yours["kind"] == "absolute":
            reasons["performance"] = "less than 1 year of history, so XIRR is not available"
        elif bench and bench["kind"] == "unavailable":
            reasons["performance"] = bench.get("reason") or "benchmark unavailable"
        else:
            reasons["performance"] = (yours or {}).get("reason") or perf.get("reason") or "no return history"
    if simi.get("similar_share") is None:
        reasons["fund_similarity"] = "no funds in the portfolio"
    inp = {"effective_holdings": conc["effective_holdings"], "avg_correlation": simi.get("avg_correlation"),
           "largest_stock": conc["largest_stock"], "largest_sector": conc["largest_sector"],
           "vol_ratio": risk.get("vol_ratio"), "dd_ratio": risk.get("dd_ratio"),
           "your_xirr": your_x, "bench_xirr": bench_x, "similar_share": simi.get("similar_share"),
           "reasons": reasons}
    out = compute_score(inp, get_config()["score"])
    risk_cov = (risk.get("coverage") or {})
    out.update({"as_of": conc["as_of"], "label": BACKTEST_LABEL,
                "coverage": {"supported_value": conc["coverage"]["supported_value"],
                             "unsupported_value": conc["coverage"]["unsupported_value"],
                             "risk_included_share": risk_cov.get("included_share"),
                             "risk_excluded": risk_cov.get("excluded", [])}})
    return out


def get_flags(session: Session, portfolio_id: str) -> dict:
    conc, risk, simi, _ = _inputs(session, portfolio_id)
    cov = conc["coverage"]
    total = cov["total_value"]
    ctx = {"positions": conc["positions"], "sectors": conc["sectors"],
           "similar_pairs": simi.get("similar_pairs"), "comovement_pairs": simi.get("comovement_pairs"),
           "vol_ratio": risk.get("vol_ratio"), "current_drawdown": risk.get("current_drawdown"),
           "unsupported_share": (cov["unsupported_value"] / total) if total else 0.0,
           "unclassified_share": (cov["unclassified_value"] / total) if total else 0.0}
    flags = build_flags(ctx, get_config()["risk_flags"])
    return {"as_of": conc["as_of"], "flags": flags, "count": len(flags)}
