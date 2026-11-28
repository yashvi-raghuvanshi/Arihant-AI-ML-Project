"""Checks every LLM reply before it reaches the user: each number must match a number in the tool
results (or the user's question), and no advice wording is allowed. Pure functions.

Numbers are compared by absolute value (a 'drawdown of 12.5%' matches -12.5) with a tolerance of 0.05.
The UI also shows a 'Source numbers' table, because a right number with the wrong label slips through."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_MASKS = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),                                         # 2026-11-28
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?[ -]{_MONTHS}\.?,?[ -]?\d{{2,4}}\b", re.I),   # 28 Nov 2026
    re.compile(rf"\b{_MONTHS}\.? \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}\b", re.I),   # Nov 28, 2026
    re.compile(rf"\b{_MONTHS}\.?,? \d{{4}}\b", re.I),                             # Nov 2026
    re.compile(r"\bnifty\s?(?:next\s?)?(?:50|100|500|midcap\s?150|smallcap\s?250|largemidcap\s?250)\b", re.I),
    re.compile(r"\b[1]\s?-?\s?year\b|\bone[- ]year\b|\blast year\b", re.I),       # "1-year back-test"
    re.compile(r"(?m)^\s*\d+[.)]\s"),                                              # list numbering
]
_NUM = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?")

_ADVICE = re.compile(
    r"\byou should\b|\bshould (?:you )?(?:buy|sell|hold|invest|switch|exit|reduce|increase|avoid|add|trim)\b"
    r"|\bi (?:recommend|suggest|advise)\b|\bwe (?:recommend|suggest|advise)\b"
    r"|\bconsider (?:buying|selling|holding|reducing|increasing|switching|exiting|adding|trimming|rebalancing)\b"
    r"|\b(?:buy|sell|hold|add|trim|exit|dump|accumulate)\b (?:more|some|it|them|this|these|that|the|your|a few)\b"
    r"|\bworth (?:buying|selling|holding)\b|\bgood (?:buy|time to (?:buy|sell))\b|\btime to (?:buy|sell|exit)\b"
    r"|\b(?:better|best|wise|smart) to (?:buy|sell|hold|switch|exit|reduce)\b|\bswitch (?:to|into)\b"
    r"|\brebalance\b|\bdiversify (?:by|into|more)\b|\bbooking profits?\b|\bcut (?:your|the) (?:position|exposure)\b",
    re.I)


def extract_numbers(text: str) -> list[float]:
    """Numbers in free text after removing dates, index names and list numbering."""
    for pat in _MASKS:
        text = pat.sub(" ", text)
    out = []
    for m in _NUM.finditer(text):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def numbers_in_obj(obj) -> list[float]:
    """Every numeric leaf plus every number written inside a string, recursively."""
    if isinstance(obj, bool) or obj is None:
        return []
    if isinstance(obj, (int, float)):
        return [float(obj)]
    if isinstance(obj, str):
        return extract_numbers(obj)
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in numbers_in_obj(v)]
    if isinstance(obj, (list, tuple)):
        return [n for v in obj for n in numbers_in_obj(v)]
    return []


def find_advice(text: str) -> str | None:
    m = _ADVICE.search(text or "")
    return m.group(0) if m else None


@dataclass
class GuardrailResult:
    passed: bool
    unsupported_numbers: list[float] = field(default_factory=list)
    advice: str | None = None
    too_long: bool = False

    def reason(self) -> str:
        parts = []
        if self.unsupported_numbers:
            nums = ", ".join(f"{n:g}" for n in self.unsupported_numbers[:5])
            parts.append(f"it contained numbers that are not in the tool results ({nums})")
        if self.advice:
            parts.append(f"it contained advice wording ('{self.advice}')")
        if self.too_long:
            parts.append("it was too long")
        return "; ".join(parts) or "unspecified problem"


def validate_reply(text: str, allowed: Iterable[float], tolerance: float = 0.05,
                   max_words: int = 150) -> GuardrailResult:
    allowed_abs = [abs(a) for a in allowed]
    bad = []
    for n in extract_numbers(text):
        if not any(abs(abs(n) - a) <= tolerance + 1e-9 for a in allowed_abs):
            bad.append(n)
    advice = find_advice(text)
    long = len(text.split()) > max_words
    return GuardrailResult(not bad and not advice and not long, bad, advice, long)
