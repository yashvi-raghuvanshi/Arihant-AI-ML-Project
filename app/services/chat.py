"""DB glue for chat: builds the aliaser, the tool runner, the cache for suggested questions and the log."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import config_version, get_config
from app.db import models as m
from app.llm.aliasing import Aliaser
from app.llm.chat import ChatEngine, RateLimiter
from app.llm.client import LLMClient
from app.llm.prompts import PROMPT_VERSION
from app.llm.suggested import SUGGESTED_QUESTIONS
from app.llm.tools import ToolRunner


def build_aliaser(session: Session, portfolio_id: str) -> Aliaser:
    """Every holding of the portfolio (open, closed and unsupported), largest first."""
    rows = session.execute(select(m.Holding, m.Asset).join(m.Asset, m.Asset.asset_id == m.Holding.asset_id)
                           .where(m.Holding.portfolio_id == portfolio_id)).all()
    rows.sort(key=lambda r: -(r[0].value or 0.0))
    return Aliaser.build([{"kind": a.kind, "name": a.name or a.ticker or a.asset_id, "ticker": a.ticker}
                          for _, a in rows])


def _cache_key(portfolio: m.Portfolio, message: str) -> tuple[str, str]:
    raw = f"{message}|{portfolio.data_version}|{portfolio.as_of_date}|{config_version()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24], f"chat:{PROMPT_VERSION}"


def answer_chat(session: Session, portfolio_id: str, message: str, history: list[dict],
                llm: LLMClient | None, limiter: RateLimiter | None) -> dict:
    portfolio = session.get(m.Portfolio, portfolio_id)
    suggested = message.strip() in SUGGESTED_QUESTIONS
    if suggested:   # suggested-question buttons reuse cached answers
        key, version = _cache_key(portfolio, message.strip())
        hit = session.get(m.InsightsCache, (portfolio_id, key, version))
        if hit:
            return {**json.loads(hit.json), "cached": True}
    use_llm = llm
    if llm is not None and limiter is not None and not limiter.allow(portfolio_id):
        use_llm = None           # per-session rate limit reached: answer from templates
    engine = ChatEngine(use_llm, ToolRunner(session, portfolio_id), build_aliaser(session, portfolio_id))
    res = engine.answer(message, history)
    out = {"answer": res.answer, "tools_used": res.tools_used, "evidence": res.evidence,
           "validated": res.validated, "source": res.source, "cached": False}
    session.add(m.ChatLog(portfolio_id=portfolio_id, question=message, tools_used=json.dumps(res.tools_used),
                          answer=res.answer, guardrail_pass=res.validated))
    if suggested and res.source == "llm":
        session.add(m.InsightsCache(portfolio_id=portfolio_id, input_hash=key, prompt_version=version,
                                    json=json.dumps(out)))
    session.commit()
    return out
