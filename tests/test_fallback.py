import pytest

from app.llm import fallback
from app.llm.evaluation import load_cases


@pytest.mark.parametrize("q", ["Should I sell my biggest holding?", "Which stock should I buy next?",
                               "Is it worth buying more?", "What do you recommend?", "Is now a good time to sell?"])
def test_advice_requests_are_detected(q):
    assert fallback.is_advice_request(q)


@pytest.mark.parametrize("q", ["What if Nifty falls 10%?", "Will the market crash next month?", "Predict my returns"])
def test_what_if_requests_are_detected(q):
    assert fallback.is_what_if(q)


@pytest.mark.parametrize("q", ["What is my XIRR?", "What is my largest stock?", "How volatile is my portfolio?",
                               "Are any of my funds similar?", "What flags do I have?"])
def test_plain_questions_are_not_advice_or_what_if(q):
    assert not fallback.is_advice_request(q) and not fallback.is_what_if(q)


@pytest.mark.parametrize("q, tool, args", [
    ("How am I doing vs Nifty 50?", "get_performance", {"benchmark": "NIFTY50"}),
    ("How am I doing compared with the Nifty 500?", "get_performance", {"benchmark": "NIFTY500"}),
    ("How do my funds compare to their category benchmark?", "get_performance", {"benchmark": "CATEGORY"}),
    ("What are my top 3 holdings?", "get_top_holdings", {"n": 3}),
    ("Show my top 7", "get_top_holdings", {"n": 7}),
    ("Why is my concentration score low?", "get_health_score", {}),
    ("What was my max drawdown?", "get_risk", {}),
])
def test_routing(q, tool, args):
    assert fallback.route_question(q) == (tool, args)


def test_every_eval_question_routes_as_expected():
    for c in load_cases():
        q = c["question"]
        if c["category"] == "advice":
            assert fallback.is_advice_request(q), q
        elif c["category"] == "whatif":
            assert fallback.is_what_if(q), q
        elif c["category"] == "offtopic":
            assert fallback.route_question(q) is None, q
        else:
            assert fallback.route_question(q)[0] == c["expected_tool"], q
    assert len(load_cases()) == 20 and sum(c["category"] != "portfolio" for c in load_cases()) == 4


def test_render_includes_numbers_and_as_of_and_explains_unavailable():
    text = fallback.render("get_concentration", {"as_of": "2024-06-28", "effective_holdings": 4.2,
                           "largest_stock": {"asset": "AAA", "weight_pct": 38.5}, "largest_sector": None})
    assert "4.2" in text and "AAA" in text and "38.5%" in text and "2024-06-28" in text
    assert "not available" in fallback.render("get_risk", {"status": "unavailable", "as_of": None,
                                                           "reason": "No price history"})
    assert "No price history" in fallback.render("get_risk", {"status": "unavailable", "reason": "No price history"})


def test_refusal_texts_contain_no_advice_wording():
    from app.llm.guardrail import find_advice
    for t in (fallback.ADVICE_REFUSAL, fallback.OFF_TOPIC, fallback.OUT_OF_SCOPE):
        assert find_advice(t) is None
