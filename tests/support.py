"""Shared test helpers for the LLM layer: scripted fake LLMs and a synthetic portfolio builder."""
import json
from datetime import date

import numpy as np
import pandas as pd

from app.llm import fallback
from app.llm.client import LLMClient, LLMError, LLMResponse, ToolCall

END = date(2024, 6, 28)


def _plain(m: dict) -> dict:
    out = {k: v for k, v in m.items() if k != "raw"}
    if out.get("tool_calls"):
        out["tool_calls"] = [{"name": c.name, "args": c.args} for c in out["tool_calls"]]
    return out


class RecordingLLM(LLMClient):
    """Base fake: records every payload that would be sent to a provider."""

    def __init__(self):
        self.calls = 0
        self.payloads: list[str] = []

    def _record(self, system, messages, tools):
        self.calls += 1
        self.payloads.append(json.dumps({"system": system, "messages": [_plain(m) for m in messages],
                                         "tools": tools}, default=str))


class ScriptedLLM(RecordingLLM):
    """Behaves like an ideal model: routes to the right tool, then states the tool result plainly.
    It also passes a bogus portfolio_id to prove the backend drops it."""

    def generate(self, system, messages, tools, max_tokens, json_mode=False):
        self._record(system, messages, tools)
        last = messages[-1]
        if last["role"] == "tool":
            tail = []
            for m in reversed(messages):
                if m["role"] != "tool":
                    break
                tail.insert(0, m)
            return LLMResponse(text=" ".join(fallback.render(m["name"], m["result"]) for m in tail))
        route = fallback.route_question(last["text"])
        if route is None:
            return LLMResponse(text=fallback.OFF_TOPIC)
        name, args = route
        return LLMResponse(tool_calls=[ToolCall(name, {**args, "portfolio_id": "injected"})])


class FailingLLM(RecordingLLM):
    def generate(self, system, messages, tools, max_tokens, json_mode=False):
        self._record(system, messages, tools)
        raise LLMError("RateLimitError")


class InsightsLLM(RecordingLLM):
    """Reads the JSON in the insights prompt and answers with valid, evidence-backed observations."""

    def __init__(self, mode="good"):
        super().__init__()
        self.mode = mode

    def generate(self, system, messages, tools, max_tokens, json_mode=False):
        self._record(system, messages, tools)
        if self.mode == "error":
            raise LLMError("Timeout")
        if self.mode == "garbage":
            return LLMResponse(text="not json at all")
        src = json.loads(messages[0]["text"].split("JSON:\n", 1)[1])
        h, c = src["health"], src["concentration"]
        items = [
            {"title": "Overall health", "severity": "medium", "evidence_keys": ["health.score"],
             "detail": f"The health score is {h['score']:g} out of {h['score_scale_max']:g}, band {h['band']}."},
            {"title": "Largest stock", "severity": "low", "evidence_keys": ["concentration.largest_stock.weight_pct"],
             "detail": f"{c['largest_stock']['asset']} is {c['largest_stock']['weight_pct']:g}% of analysed value."},
            {"title": "Effective holdings", "severity": "info", "evidence_keys": ["concentration.effective_holdings"],
             "detail": f"Effective holdings are {c['effective_holdings']:g}."},
        ]
        if self.mode == "advice":
            items[1]["detail"] = "You should sell this stock."
        return LLMResponse(text="```json\n" + json.dumps(items) + "\n```")


# ------------------------------------------------------------- synthetic portfolio (DB)

def synthetic(seed, start="2023-01-02", drift=0.0004, vol=0.012, base=100.0):
    idx = pd.bdate_range(start, END)
    r = np.random.default_rng(seed).normal(drift, vol, len(idx))
    close = base * np.cumprod(1 + r)
    return pd.DataFrame({"date": [d.date() for d in idx], "close": close, "adj_close": close})


def seed_of(text):
    return sum(ord(c) * (i + 1) for i, c in enumerate(str(text)))


NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Alpha Mutual Fund

100001;INF000000001;-;Alpha Bluechip Fund - Direct Plan - Growth;150.0;28-Jun-2024
100002;INF000000002;-;Delta Large Cap Fund - Direct Plan - Growth;120.0;28-Jun-2024
"""


def build_portfolio(session, tmp_path):
    """3 stocks (AAA, BBB, CCC) + 2 large-cap funds, synthetic prices, NIFTY500/50/100 index files."""
    from app.data.benchmarks import store_benchmark
    from app.data.mapping import load_nifty500
    from app.data.service import Fetchers, enrich_portfolio
    from app.db.repository import create_portfolio_from_ledger, replace_cas_ledger
    from app.parsers.cas_parser import parse_cas_dict
    from app.parsers.csv_parser import parse_ledger_bytes

    n = tmp_path / "n500.csv"
    n.write_text("Company Name,Industry,Symbol,Series,ISIN Code\nAAA Ltd.,S1,AAA,EQ,\nBBB Ltd.,S2,BBB,EQ,\nCCC Ltd.,S1,CCC,EQ,\n")
    header = "txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount\n"
    csv = header + "2023-01-02,AAA,NSE,,BUY,10,100,0,\n2023-01-02,BBB,NSE,,BUY,20,100,0,\n2023-01-02,CCC,NSE,,BUY,15,100,0,\n"
    p = create_portfolio_from_ledger(session, parse_ledger_bytes(csv.encode(), "x.csv"))
    names = {"INF000000001": "Alpha Bluechip Fund", "INF000000002": "Delta Large Cap Fund"}
    schemes = [{"scheme": names[i], "isin": i, "amfi": None, "type": "EQUITY", "open": 0, "close": 10.0,
                "valuation": {"date": END, "value": 1000},
                "transactions": [{"date": date(2023, 1, 2), "type": "PURCHASE", "units": 10.0, "amount": 1000, "nav": 100}]}
               for i in names]
    replace_cas_ledger(session, p.id, parse_cas_dict({"cas_type": "DETAILED", "folios": [{"schemes": schemes}]}))
    fetchers = Fetchers(stock_history=lambda t, y: synthetic(seed_of(t)), mf_history=lambda c: synthetic(seed_of(c)),
                        amfi_navall=lambda: NAVALL)
    from app.data.mapping import load_nifty500 as _l
    enrich_portfolio(session, p.id, fetchers, n500=_l(n), today=date(2024, 6, 30), amfi_cache_file=tmp_path / "navall.txt")
    for i, name in enumerate(("NIFTY500", "NIFTY50", "NIFTY100")):
        df = synthetic(900 + i, start="2022-06-01", vol=0.009, base=30000.0)
        store_benchmark(session, name, pd.Series(df["close"].to_numpy(), index=df["date"]))
    session.commit()
    return p
