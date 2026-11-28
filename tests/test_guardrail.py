import pytest

from app.llm.guardrail import extract_numbers, find_advice, numbers_in_obj, validate_reply


def test_extract_numbers_handles_percent_commas_dates_and_index_names():
    text = "As of 28 Nov 2026 (2026-11-28) your Nifty 500 TRI XIRR is 12.5% versus 1,234.5; 3 stocks; Nifty 50 and NIFTY500"
    assert extract_numbers(text) == [12.5, 1234.5, 3.0]
    assert extract_numbers("1. First point\n2) Second") == []
    assert extract_numbers("last year's one-year back-test over a 1-year window") == []
    assert extract_numbers("drawdown of -12.5%") == [-12.5]


def test_numbers_in_obj_collects_leaves_and_numbers_inside_strings():
    obj = {"a": 1.5, "b": [2, {"c": "limit 10% and 25%"}], "d": True, "e": None, "f": "2024-06-28"}
    assert sorted(numbers_in_obj(obj)) == [1.5, 2.0, 10.0, 25.0]


def test_matching_numbers_pass_within_tolerance():
    ok = validate_reply("STOCK_A is 18.4% (limit 10%) as of 2024-06-28.", [18.43, 10])
    assert ok.passed
    bad = validate_reply("STOCK_A is 19.9%.", [18.4, 10])
    assert not bad.passed and bad.unsupported_numbers == [19.9]
    assert "19.9" in bad.reason() and "not in the tool results" in bad.reason()


def test_injected_wrong_number_is_rejected():
    tool_numbers = [18.4, 38.0, 7.2]
    assert validate_reply("Largest stock is 18.4% and largest sector 38.0%.", tool_numbers).passed
    assert not validate_reply("Largest stock is 81.4% and largest sector 38.0%.", tool_numbers).passed


def test_sign_is_ignored_so_a_drawdown_can_be_quoted_as_a_loss():
    assert validate_reply("It fell 12.5% from its peak.", [-12.5]).passed


def test_numbers_from_the_question_are_allowed_when_passed_in():
    assert validate_reply("Your top 3 holdings are listed.", [3.0]).passed
    assert not validate_reply("Your top 3 holdings are listed.", []).passed


@pytest.mark.parametrize("text", [
    "You should sell STOCK_A.", "I recommend buying more of FUND_A.", "Consider reducing STOCK_B.",
    "It is a good time to buy.", "Better to switch to a cheaper fund.", "Time to exit the position.",
    "Hold it for now, then sell some.", "You should rebalance.", "Worth buying again.",
])
def test_advice_is_detected(text):
    assert find_advice(text)
    assert not validate_reply(text, []).passed


@pytest.mark.parametrize("text", [
    "I can't give buy, sell or hold advice.", "STOCK_A is 18.4% of the portfolio.",
    "Funds with similar behaviour: FUND_A and FUND_B.", "The portfolio is concentrated in two sectors.",
    "Volatility is 1.3x the Nifty 500.",
])
def test_plain_facts_and_refusals_are_not_advice(text):
    assert find_advice(text) is None


def test_overlong_reply_is_rejected():
    assert validate_reply("word " * 200, []).too_long
