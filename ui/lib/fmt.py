"""Number formatting (no Streamlit/Plotly imports, so it is unit-testable)."""
import re


def inr(x) -> str:
    """Indian digit grouping: 1234567.8 -> Rs 12,34,568."""
    if x is None:
        return "n/a"
    n = int(round(abs(x)))
    s = str(n)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if x < 0 else "") + "\u20b9" + s


def pct(x, digits: int = 1, signed: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:+.{digits}f}%" if signed else f"{x * 100:.{digits}f}%"


def pts(x, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:+.{digits}f} pts"


def num(x, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


_SPACED_DASH = re.compile(r"\s[-\u2013\u2014]\s")
_MINUS = re.compile(r"(?<![\w.])-(?=[\d\u20b9])")


def tidy(text) -> str:
    """Display clean-up only: ' - ' separators become commas, a leading minus becomes a true minus sign."""
    if text is None:
        return ""
    return _MINUS.sub("\u2212", _SPACED_DASH.sub(", ", str(text)))
