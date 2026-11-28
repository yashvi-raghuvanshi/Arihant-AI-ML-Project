"""Replace holding names with aliases (STOCK_A, FUND_B) before anything reaches the LLM provider.
The mapping lives only in the backend process; replies are mapped back before they leave the API.
Pure functions."""
from __future__ import annotations

import re
from dataclasses import dataclass

_SUFFIX = re.compile(r"\s+(?:ltd\.?|limited|inc\.?|corp\.?|corporation)$", re.I)
_TOKEN = re.compile(r"\b(?:STOCK|FUND)_[A-Z]{1,3}\b")


def letters(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA ..."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


@dataclass(frozen=True)
class AliasEntry:
    alias: str
    display: str
    terms: tuple[str, ...]


class Aliaser:
    def __init__(self, entries: list[AliasEntry]):
        self.entries = entries
        self._display = {e.alias: e.display for e in entries}
        pats = []
        for e in entries:
            for t in e.terms:
                t = t.strip()
                if len(t) >= 2:
                    pats.append((t, e.alias))
        pats.sort(key=lambda x: -len(x[0]))             # longest name first
        self._patterns = [
            (re.compile(r"(?<![A-Za-z0-9_])" + re.escape(t) + r"(?![A-Za-z0-9_])",
                        0 if len(t) <= 2 else re.I), alias)   # 2-letter tickers: exact case only
            for t, alias in pats]

    @classmethod
    def build(cls, assets: list[dict]) -> "Aliaser":
        """assets: [{kind: STOCK|MF, name, ticker?}] ordered by value (largest first)."""
        counts = {"STOCK": 0, "FUND": 0}
        entries = []
        for a in assets:
            kind = "STOCK" if a["kind"] == "STOCK" else "FUND"
            alias = f"{kind}_{letters(counts[kind])}"
            counts[kind] += 1
            name = a["name"]
            terms = {name, _SUFFIX.sub("", name)}
            if a.get("ticker"):
                terms.add(a["ticker"])
            entries.append(AliasEntry(alias, name, tuple(sorted(terms, key=len, reverse=True))))
        return cls(entries)

    def to_alias(self, text: str) -> str:
        for pat, alias in self._patterns:
            text = pat.sub(alias, text)
        return text

    def from_alias(self, text: str) -> str:
        return _TOKEN.sub(lambda m: self._display.get(m.group(0), m.group(0)), text)

    def _walk(self, obj, fn):
        if isinstance(obj, str):
            return fn(obj)
        if isinstance(obj, dict):
            return {k: self._walk(v, fn) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self._walk(v, fn) for v in obj]
        return obj

    def alias_obj(self, obj):
        return self._walk(obj, self.to_alias)

    def unalias_obj(self, obj):
        return self._walk(obj, self.from_alias)

    def names(self) -> list[str]:
        return [t for e in self.entries for t in e.terms]
