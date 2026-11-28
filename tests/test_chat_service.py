"""Chat + insights through the DB layer, the 20-question evaluation, and the privacy check.
Needs SQLAlchemy."""
import re

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.db.session import get_engine, init_db, make_session_factory
from app.llm.chat import RateLimiter
from app.llm.evaluation import check_case, load_cases
from app.llm.guardrail import extract_numbers
from app.llm.suggested import SUGGESTED_QUESTIONS
from app.services.chat import answer_chat
from app.services.insights import get_insights
from support import FailingLLM, InsightsLLM, ScriptedLLM, build_portfolio


@pytest.fixture
def session():
    engine = get_engine("sqlite:///:memory:")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


@pytest.fixture
def portfolio(session, tmp_path):
    return build_portfolio(session, tmp_path)


def ask(session, p, q, llm=None, limiter=None, history=None):
    return answer_chat(session, p.id, q, history or [], llm, limiter)


# ----------------------------------------------------------------- evaluation

def test_chat_eval_all_20_questions(session, portfolio):
    llm, failures = ScriptedLLM(), []
    for case in load_cases():
        res = ask(session, portfolio, case["question"], llm)
        fails = check_case(case, res)
        if fails:
            failures.append((case["id"], case["question"], fails, res["answer"][:150]))
    assert failures == []


def test_eval_without_an_llm_uses_templates_and_still_passes(session, portfolio):
    for case in load_cases():
        res = ask(session, portfolio, case["question"], None)
        assert check_case(case, res) == [], case["question"]
        assert res["source"] == "template"


def test_eval_with_a_failing_provider_still_answers(session, portfolio):
    llm = FailingLLM()
    res = ask(session, portfolio, "What is my largest stock?", llm)
    assert res["source"] == "template" and res["tools_used"] == ["get_concentration"] and "AAA Ltd." in res["answer"] or "BBB Ltd." in res["answer"] or "CCC Ltd." in res["answer"]


# -------------------------------------------------------------------- privacy

def _secret_terms(session, pid):
    rows = session.execute(select(m.Holding, m.Asset).join(m.Asset, m.Asset.asset_id == m.Holding.asset_id)
                           .where(m.Holding.portfolio_id == pid)).all()
    names = set()
    for _, a in rows:
        names |= {x for x in (a.name, a.ticker, a.isin, a.asset_id) if x}
        if a.name:
            names.add(re.sub(r"\s+(Ltd\.?|Limited)$", "", a.name))
    rupees = {round(h.value) for h, _ in rows if h.value and h.value > 150} | {round(h.cost) for h, _ in rows if h.cost and h.cost > 150}
    rupees.add(round(sum(h.value or 0 for h, _ in rows)))
    return names, rupees


def test_llm_payloads_contain_no_names_pan_or_rupee_values(session, portfolio):
    llm = ScriptedLLM()
    for case in load_cases():
        # the user types real names in some questions
        q = case["question"].replace("my biggest holding", "AAA Ltd.").replace("my largest stock", "AAA")
        ask(session, portfolio, q, llm)
    ask(session, portfolio, "How is AAA doing compared with Delta Large Cap Fund and itc?", llm)
    get_insights(session, portfolio.id, InsightsLLM())     # insights path is checked below too
    assert llm.calls > 10
    names, rupees = _secret_terms(session, portfolio.id)
    blob = "\n".join(llm.payloads)
    for term in names:
        assert term not in blob, f"name leaked to the LLM: {term}"
    assert "STOCK_A" in blob and "FUND_A" in blob
    assert not re.search(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", blob), "PAN-like text in payload"
    assert "\u20b9" not in blob and "Rs." not in blob
    sent_numbers = {round(abs(n)) for n in extract_numbers(blob)}
    leaked = sent_numbers & rupees
    assert not leaked, f"rupee amounts in payload: {leaked}"


def test_insights_payload_has_no_names_or_rupees_either(session, portfolio):
    llm = InsightsLLM()
    get_insights(session, portfolio.id, llm)
    names, rupees = _secret_terms(session, portfolio.id)
    blob = llm.payloads[0]
    assert not [t for t in names if t in blob]
    assert not ({round(abs(n)) for n in extract_numbers(blob)} & rupees)


# --------------------------------------------------------------- service behaviour

def test_chat_is_logged_and_deleted_with_the_portfolio(session, portfolio):
    from app.db.repository import delete_portfolio
    ask(session, portfolio, "What is my health score?", ScriptedLLM())
    log = session.scalars(select(m.ChatLog)).one()
    assert log.question == "What is my health score?" and log.guardrail_pass is True and "get_health_score" in log.tools_used
    delete_portfolio(session, portfolio.id)
    assert session.scalar(select(func.count()).select_from(m.ChatLog)) == 0


def test_suggested_questions_reuse_cached_answers_until_data_changes(session, portfolio):
    llm = ScriptedLLM()
    q = SUGGESTED_QUESTIONS[1]                              # "What are my top 5 holdings?"
    first = ask(session, portfolio, q, llm)
    calls = llm.calls
    second = ask(session, portfolio, q, llm)
    assert first["cached"] is False and second["cached"] is True and llm.calls == calls
    assert second["answer"] == first["answer"]
    portfolio.data_version += 1                             # a new upload changes the data
    session.commit()
    assert ask(session, portfolio, q, llm)["cached"] is False


def test_typed_questions_are_not_cached(session, portfolio):
    llm = ScriptedLLM()
    ask(session, portfolio, "What is my largest stock?", llm)
    n = llm.calls
    ask(session, portfolio, "What is my largest stock?", llm)
    assert llm.calls > n


def test_per_session_rate_limit_falls_back_to_templates(session, portfolio):
    llm, limiter = ScriptedLLM(), RateLimiter(1, 600)
    a = ask(session, portfolio, "What is my largest stock?", llm, limiter)
    b = ask(session, portfolio, "How volatile is my portfolio?", llm, limiter)
    assert a["source"] == "llm" and b["source"] == "template" and b["tools_used"] == ["get_risk"]


def test_history_is_accepted(session, portfolio):
    hist = [{"role": "user", "content": "What is my largest stock?"}, {"role": "assistant", "content": "AAA Ltd. is 38%."}]
    assert ask(session, portfolio, "And my health score?", ScriptedLLM(), history=hist)["tools_used"] == ["get_health_score"]


# --------------------------------------------------------------------- insights

def test_insights_one_llm_call_per_data_change_and_cached(session, portfolio):
    llm = InsightsLLM()
    first = get_insights(session, portfolio.id, llm)
    second = get_insights(session, portfolio.id, llm)
    assert first["source"] == "llm" and first["cached"] is False and 3 <= len(first["insights"]) <= 5
    assert second["cached"] is True and llm.calls == 1
    assert all(i["severity"] in ("high", "medium", "low", "info") and i["evidence_keys"] for i in first["insights"])
    assert not any("STOCK_" in i["detail"] or "FUND_" in i["detail"] for i in first["insights"])   # mapped back
    assert session.scalar(select(func.count()).select_from(m.InsightsCache)) == 1


def test_insights_new_data_means_a_new_call(session, portfolio):
    llm = InsightsLLM()
    get_insights(session, portfolio.id, llm)
    h = session.scalars(select(m.Holding).where(m.Holding.quantity > 0, m.Holding.asset_id.like("NSE:%"))).first()
    h.quantity += 5
    h.value = (h.value or 0) * 3                            # changes weights, so the input numbers change
    session.commit()
    get_insights(session, portfolio.id, llm)
    assert llm.calls == 2


@pytest.mark.parametrize("mode", ["garbage", "advice"])
def test_invalid_llm_insights_fall_back_to_templates_and_are_cached(session, portfolio, mode):
    llm = InsightsLLM(mode)
    a = get_insights(session, portfolio.id, llm)
    b = get_insights(session, portfolio.id, llm)
    assert a["source"] == "template" and 1 <= len(a["insights"])
    assert b["cached"] is True and llm.calls == 1


def test_llm_error_gives_templates_and_retries_next_time(session, portfolio):
    llm = InsightsLLM("error")
    a = get_insights(session, portfolio.id, llm)
    get_insights(session, portfolio.id, llm)
    assert a["source"] == "template" and llm.calls == 2


def test_no_llm_gives_templates(session, portfolio):
    out = get_insights(session, portfolio.id, None)
    assert out["source"] == "template" and out["as_of"] == "2024-06-28"
