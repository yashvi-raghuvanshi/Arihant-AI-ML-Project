"""Insights: one LLM call per data change, cached in insights_cache keyed on the hash of the input
numbers plus the prompt version. Invalid or unavailable LLM output falls back to templates."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.config import get_config
from app.db import models as m
from app.llm.client import LLMClient, LLMError
from app.llm.insights import input_hash, parse_insights, template_insights, validate_insights
from app.llm.prompts import INSIGHTS_PROMPT, PROMPT_VERSION, SYSTEM_PROMPT
from app.llm.tools import ToolRunner
from app.services.chat import build_aliaser

MIN_ITEMS = 3


def _bundle(runner: ToolRunner) -> dict:
    """Compact, percentage-only numbers for everything the dashboard shows (real names)."""
    return {"health": runner("get_health_score", {}), "concentration": runner("get_concentration", {}),
            "risk": runner("get_risk", {}), "similarity": runner("get_similarity", {}),
            "performance": runner("get_performance", {"benchmark": "NIFTY500"}),
            "flags": runner("get_flags", {})}


def get_insights(session: Session, portfolio_id: str, llm: LLMClient | None) -> dict:
    raw = _bundle(ToolRunner(session, portfolio_id))
    aliaser = build_aliaser(session, portfolio_id)
    aliased = aliaser.alias_obj(raw)
    key = input_hash(aliased)
    as_of = (raw["concentration"] or {}).get("as_of")

    hit = session.get(m.InsightsCache, (portfolio_id, key, PROMPT_VERSION))
    if hit:
        return {**json.loads(hit.json), "as_of": as_of, "cached": True}

    def result(items, source, cache):
        out = {"source": source, "insights": items}
        if cache:
            session.add(m.InsightsCache(portfolio_id=portfolio_id, input_hash=key, prompt_version=PROMPT_VERSION,
                                        json=json.dumps(out)))
            session.commit()
        return {**out, "as_of": as_of, "cached": False}

    template = lambda: [aliaser.unalias_obj(i) for i in template_insights(raw)]
    if llm is None:
        return result(template(), "template", cache=False)
    try:
        resp = llm.generate(SYSTEM_PROMPT, [{"role": "user", "text": INSIGHTS_PROMPT + json.dumps(aliased)}], None,
                            get_config()["llm"]["insights_max_output_tokens"], json_mode=True)
    except LLMError:
        return result(template(), "template", cache=False)       # retry on the next request
    try:
        items = validate_insights(parse_insights(resp.text or ""), aliased)
    except (ValueError, TypeError):
        items = []
    if len(items) >= MIN_ITEMS:
        return result([aliaser.unalias_obj(i) for i in items], "llm", cache=True)
    return result(template(), "template", cache=True)             # do not pay for a second call
