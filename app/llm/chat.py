"""Chat engine: tool calling (not RAG), aliasing, guardrail, one retry, template fallback.

Order of defence:
  1. Advice requests and what-if/forecast requests never reach the LLM (template refusal).
  2. Question and history are aliased (STOCK_A, FUND_B); tool results are aliased and carry no rupee values.
  3. The LLM may call up to 3 rounds of tools; its final reply must pass the guardrail
     (every number in the tool results or question, no advice wording, short enough).
  4. One retry naming the error, then a template answer built from the tool results.
  5. Any provider problem (no key, no network, timeout, rate limit) goes straight to the template answer.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable

from app.config import get_config
from app.llm import fallback
from app.llm.aliasing import Aliaser
from app.llm.client import LLMClient, LLMError, ToolCall
from app.llm.guardrail import numbers_in_obj, extract_numbers, validate_reply
from app.llm.prompts import RETRY_TEMPLATE, SYSTEM_PROMPT
from app.llm.tools import TOOL_DECLARATIONS, evidence_rows, validate_args


@dataclass
class ChatResult:
    answer: str
    tools_used: list[str] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    validated: bool = True
    source: str = "template"        # "llm" or "template"


class RateLimiter:
    """Sliding window per key (a portfolio session). In memory; resets on restart."""

    def __init__(self, max_calls: int, per_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.max_calls, self.per, self.clock = max_calls, per_seconds, clock
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now, q = self.clock(), self._hits[key]
        while q and now - q[0] > self.per:
            q.popleft()
        if len(q) >= self.max_calls:
            return False
        q.append(now)
        return True


@dataclass
class _Record:
    name: str
    args: dict
    raw: dict
    aliased: dict


class ChatEngine:
    def __init__(self, llm: LLMClient | None, run_tool: Callable[[str, dict], dict], aliaser: Aliaser,
                 system: str = SYSTEM_PROMPT):
        self.llm, self.run_tool, self.aliaser, self.system = llm, run_tool, aliaser, system
        self.cfg = get_config()["llm"]

    # ------------------------------------------------------------------ public
    def answer(self, message: str, history: list[dict] | None = None) -> ChatResult:
        message = message.strip()
        if fallback.is_advice_request(message):
            return ChatResult(fallback.ADVICE_REFUSAL)
        if fallback.is_what_if(message):
            return ChatResult(fallback.OUT_OF_SCOPE)
        if self.llm is not None:
            try:
                res = self._llm_answer(message, history or [])
                if res is not None:
                    return res
            except LLMError:
                pass
        return self._template_answer(message)

    # ------------------------------------------------------------------ LLM path
    def _history_messages(self, history: list[dict]) -> list[dict]:
        keep = history[-(self.cfg["history_turns"] * 2):]
        out = []
        for h in keep:
            if h.get("role") in ("user", "assistant") and h.get("content"):
                out.append({"role": h["role"], "text": self.aliaser.to_alias(str(h["content"])[:600])})
        return out

    def _run(self, call: ToolCall, allowed: list[float]) -> _Record:
        try:
            args = validate_args(call.name, call.args)       # drops portfolio_id and unknown keys
            raw = self.run_tool(call.name, args)
        except ValueError as exc:
            args, raw = {}, {"error": str(exc)}
        except Exception:
            args, raw = {}, {"error": "the tool failed"}
        aliased = self.aliaser.alias_obj(raw)
        allowed.extend(numbers_in_obj(aliased))
        allowed.extend(numbers_in_obj(args))
        return _Record(call.name, args, raw, aliased)

    def _llm_answer(self, message: str, history: list[dict]) -> ChatResult | None:
        msgs = self._history_messages(history)
        q = self.aliaser.to_alias(message)
        msgs.append({"role": "user", "text": q})
        allowed = extract_numbers(q) + [n for m in msgs for n in extract_numbers(m["text"])]
        records: list[_Record] = []
        final = None
        for _ in range(self.cfg["max_tool_rounds"]):
            resp = self.llm.generate(self.system, msgs, TOOL_DECLARATIONS, self.cfg["max_output_tokens"])
            if resp.tool_calls:
                msgs.append({"role": "assistant", "text": resp.text, "tool_calls": resp.tool_calls, "raw": resp.raw})
                for call in resp.tool_calls[:4]:
                    rec = self._run(call, allowed)
                    records.append(rec)
                    msgs.append({"role": "tool", "name": call.name, "result": rec.aliased})
                continue
            final = (resp.text or "").strip()
            break
        if not final:
            return None
        tol, words = self.cfg["number_tolerance"], self.cfg["max_reply_words"]
        check = validate_reply(final, allowed, tol, words)
        if not check.passed:    # one retry, naming the error
            msgs.append({"role": "assistant", "text": final})
            msgs.append({"role": "user", "text": RETRY_TEMPLATE.format(reason=check.reason())})
            resp = self.llm.generate(self.system, msgs, None, self.cfg["max_output_tokens"])
            final = (resp.text or "").strip()
            check = validate_reply(final, allowed, tol, words)
            if not final or not check.passed:
                return None
        return ChatResult(answer=self.aliaser.from_alias(final), tools_used=_unique(r.name for r in records),
                          evidence=self._evidence(records), validated=True, source="llm")

    # --------------------------------------------------------------- template path
    def _template_answer(self, message: str) -> ChatResult:
        route = fallback.route_question(message)
        if route is None:
            return ChatResult(fallback.OFF_TOPIC)
        name, args = route
        rec = self._run(ToolCall(name, args), [])
        if "error" in rec.raw:
            return ChatResult("I couldn't compute that right now.", [name], [], True, "template")
        return ChatResult(fallback.render(name, rec.raw), [name], self._evidence([rec]), True, "template")

    @staticmethod
    def _evidence(records: list[_Record]) -> list[dict]:
        rows, seen = [], set()
        for r in records:
            key = (r.name, json.dumps(r.args, sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            rows.extend(evidence_rows(r.name, r.raw))
        return rows[:40]


def _unique(items) -> list[str]:
    out = []
    for i in items:
        if i not in out:
            out.append(i)
    return out
