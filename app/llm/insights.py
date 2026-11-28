"""Portfolio insights: ONE LLM call per data change (cached), validated, with a template fallback.
Pure functions; the DB glue and cache live in services/insights.py."""
from __future__ import annotations

import hashlib
import json
import re

from app.llm.guardrail import find_advice, numbers_in_obj, validate_reply

SEVERITIES = ("high", "medium", "low", "info")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


def input_hash(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:24]


def all_paths(obj, prefix: str = "") -> set[str]:
    """Every dotted path (and prefix) in the input, e.g. 'concentration.largest_stock.weight_pct'."""
    out: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            out.add(p)
            out |= all_paths(v, p)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            p = f"{prefix}.{i}"
            out.add(p)
            out |= all_paths(v, p)
    return out


def parse_insights(text: str) -> list[dict]:
    text = _FENCE.sub("", (text or "").strip())
    data = json.loads(text)
    if isinstance(data, dict):                   # tolerate {"insights": [...]}
        data = data.get("insights", [])
    if not isinstance(data, list):
        raise ValueError("insights must be a list")
    return data


def validate_insights(items: list[dict], source_input: dict, tolerance: float = 0.05) -> list[dict]:
    """Keep only well-formed items whose numbers all come from the input, with real evidence paths and no advice."""
    allowed, paths = numbers_in_obj(source_input), all_paths(source_input)
    clean = []
    for it in items:
        if not isinstance(it, dict):
            continue
        title, detail = str(it.get("title", "")).strip(), str(it.get("detail", "")).strip()
        keys = it.get("evidence_keys")
        sev = str(it.get("severity", "")).strip().lower()
        if not title or not detail or sev not in SEVERITIES or not isinstance(keys, list) or not keys:
            continue
        if any(not isinstance(k, str) or k not in paths for k in keys):
            continue
        if find_advice(title) or not validate_reply(f"{title}. {detail}", allowed, tolerance, 200).passed:
            continue
        clean.append({"title": title, "detail": detail, "evidence_keys": keys, "severity": sev})
    return clean[:5]


_SEV = {"High": "high", "Medium": "medium", "Low": "low", "Info": "info"}


def template_insights(src: dict) -> list[dict]:
    """Deterministic observations from the same compact input (no LLM). Numbers come straight from it."""
    out: list[dict] = []
    health = src.get("health") or {}
    if health.get("score") is not None:
        sev = {"Healthy": "low", "Needs attention": "medium", "High risk": "high"}.get(health.get("band"), "info")
        out.append({"title": f"Health score {health['score']:g} ({health['band']})",
                    "detail": f"The five-part health score is {health['score']:g}, in the {health['band']} band.",
                    "evidence_keys": ["health.score", "health.band"], "severity": sev})
    for i, f in enumerate((src.get("flags") or {}).get("flags", [])[:2]):
        out.append({"title": f.get("detail", "").split(" (")[0][:80] or f["rule"], "detail": f["detail"],
                    "evidence_keys": [f"flags.flags.{i}.detail"], "severity": _SEV.get(f["severity"], "info")})
    conc = src.get("concentration") or {}
    if conc.get("largest_stock"):
        ls = conc["largest_stock"]
        out.append({"title": f"Largest stock: {ls['asset']}",
                    "detail": f"{ls['asset']} is {ls['weight_pct']:g}% of supported value; effective holdings are {conc.get('effective_holdings'):g}."
                    if conc.get("effective_holdings") is not None else f"{ls['asset']} is {ls['weight_pct']:g}% of supported value.",
                    "evidence_keys": ["concentration.largest_stock.weight_pct"], "severity": "info"})
    perf = src.get("performance") or {}
    if perf.get("your_pct") is not None and perf.get("benchmark_pct") is not None:
        out.append({"title": f"{perf['measure']} versus Nifty 500 TRI",
                    "detail": f"{perf['measure']} is {perf['your_pct']:g}% against {perf['benchmark_pct']:g}% "
                              f"for the benchmark, a difference of {perf['excess_pts']:g} points.",
                    "evidence_keys": ["performance.your_pct", "performance.benchmark_pct"], "severity": "info"})
    risk = src.get("risk") or {}
    if risk.get("volatility_ratio_vs_nifty500") is not None:
        out.append({"title": "Volatility compared with the market",
                    "detail": f"Back-test volatility is {risk['volatility_ratio_vs_nifty500']:g}x the Nifty 500.",
                    "evidence_keys": ["risk.volatility_ratio_vs_nifty500"], "severity": "info"})
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(out, key=lambda x: order[x["severity"]])[:5]
