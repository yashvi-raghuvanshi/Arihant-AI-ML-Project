"""CAMS / KFintech CAS parser (mutual funds) built on casparser.

Privacy: only scheme-level data is read from casparser's output. Name, PAN, email, mobile,
address and folio numbers are never copied anywhere. The password is used once, never
stored, never logged, and never placed in an error message.

Tax lines: on a CAS the purchase amount already includes stamp duty, so stamp duty is NOT
added to cost. STT and TDS are deducted, so they are added to `charges` of the same-day
redemption (or dividend), which the returns code subtracts from proceeds.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from app.config import cas_limit_bytes
from app.parsers.csv_parser import AssetInfo, HoldingPosition, ParsedLedger, ParsedTransaction
from app.parsers.errors import LedgerError
from app.parsers.fifo import FifoBook

UNIT_TOL = 0.001  # CAS units carry 3 decimals
WRONG_PASSWORD_MSG = "Could not open the PDF. Check the CAS password."
NOT_CAS_MSG = "This does not look like a CAMS/KFintech CAS."

BUY_TYPES = {"PURCHASE", "PURCHASE_SIP", "SWITCH_IN", "SWITCH_IN_MERGER"}
SELL_TYPES = {"REDEMPTION", "SWITCH_OUT", "SWITCH_OUT_MERGER"}
TAX_TYPES = {"STAMP_DUTY_TAX", "STT_TAX", "TDS_TAX"}
FOLDED_TAX_TYPES = {"STT_TAX", "TDS_TAX"}  # stamp duty is already inside the purchase amount
_TYPE_ORDER = {"BUY": 0, "BONUS": 0, "DIVIDEND": 1, "SELL": 2}

# Keywords that mark a scheme as non-equity. Index funds are equity and are NOT listed here.
_NON_EQUITY = [
    ("ETF", r"\bETF\b|EXCHANGE TRADED"), ("Liquid/overnight", r"\bLIQUID\b|\bOVERNIGHT\b"),
    ("Debt", r"\bDEBT\b|\bBOND\b|\bGILT\b|MONEY MARKET|CREDIT RISK|\bFLOATER\b|\bFMP\b|FIXED MATURITY|\bDURATION\b|BANKING AND PSU"),
    ("Hybrid", r"HYBRID|BALANCED|ASSET ALLOCATION|MULTI ASSET|EQUITY SAVINGS|\bARBITRAGE\b"),
    ("Fund of funds", r"FUND OF FUND|\bFOF\b"),
    ("Gold/silver", r"\bGOLD\b|\bSILVER\b"),
]


@dataclass
class ParsedCas(ParsedLedger):
    statement_type: str = "DETAILED"  # DETAILED / SUMMARY
    statement_from: date | None = None
    statement_to: date | None = None
    as_of_date: date | None = None    # latest NAV date on the statement


# ------------------------------------------------------------------ public API

def parse_cas_file(path: str | Path, password: str, delete_after: bool = False) -> ParsedCas:
    """Read a CAS PDF with casparser and parse it. The raw file is removed in `finally`
    when delete_after is True."""
    p = Path(path)
    try:
        limit = cas_limit_bytes()
        if p.stat().st_size > limit:
            raise LedgerError("file_too_large", f"File is larger than {limit // (1024 * 1024)} MB.")
        with open(p, "rb") as fh:
            if fh.read(5) != b"%PDF-":
                raise LedgerError("not_a_cas", NOT_CAS_MSG)
        return parse_cas_dict(_read_with_casparser(str(p), password))
    finally:
        if delete_after:
            p.unlink(missing_ok=True)


def classify_scheme(name: str, scheme_type: str | None) -> tuple[bool, str | None]:
    """(supported, reason). Non-equity schemes are shown by value but excluded from risk metrics."""
    if scheme_type and scheme_type.upper() == "DEBT":
        return False, "Debt scheme: shown by value, excluded from risk metrics."
    upper = (name or "").upper()
    for label, pattern in _NON_EQUITY:
        if re.search(pattern, upper):
            return False, f"Non-equity scheme ({label}): shown by value, excluded from risk metrics."
    return True, None


# ---------------------------------------------------------------- casparser I/O

def _read_with_casparser(path: str, password: str) -> dict:
    try:
        import casparser
    except ImportError:
        raise LedgerError("cas_parser_unavailable", "CAS support is not installed on the server.") from None
    try:
        result = casparser.read_cas_pdf(path, password, output="dict")
    except Exception as exc:  # message is never shown: it could echo input
        if "IncorrectPasswordError" in {c.__name__ for c in type(exc).__mro__}:
            raise LedgerError("bad_cas_password", WRONG_PASSWORD_MSG) from None
        raise LedgerError("not_a_cas", NOT_CAS_MSG) from None
    if isinstance(result, str):
        result = json.loads(result)
    elif not isinstance(result, dict) and hasattr(result, "model_dump"):
        result = result.model_dump()
    if not isinstance(result, dict):
        raise LedgerError("not_a_cas", NOT_CAS_MSG)
    return result


# ------------------------------------------------------------------- helpers

def _f(x) -> float | None:
    if x is None or x == "":
        return None
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def _d(x) -> date | None:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    if isinstance(x, str):
        for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(x.strip(), fmt).date()
            except ValueError:
                pass
    return None


def _t(x) -> str:
    x = getattr(x, "value", x)
    return str(x or "").upper().split(".")[-1].strip()


# ------------------------------------------------------------------ main parse

@dataclass
class _Part:  # one scheme inside one folio
    name: str
    isin: str | None
    amfi: str | None
    stype: str | None
    opening: float
    closing: float
    value: float | None
    val_date: date | None
    txns: list[dict]


def parse_cas_dict(data: dict) -> ParsedCas:
    """Pure function over casparser's dict output (testable without a PDF)."""
    folios = data.get("folios") if isinstance(data, dict) else None
    if not isinstance(folios, list):
        raise LedgerError("not_a_cas", NOT_CAS_MSG)

    cas = ParsedCas()
    period = data.get("statement_period") or {}
    cas.statement_from, cas.statement_to = _d(period.get("from")), _d(period.get("to"))

    groups: dict[str, list[_Part]] = {}
    any_txn = False
    for folio in folios:
        for s in (folio.get("schemes") or []):  # folio number itself is never read
            name = str(s.get("scheme") or "Unnamed scheme").strip()
            isin = (str(s.get("isin")).strip().upper() or None) if s.get("isin") else None
            amfi = str(s.get("amfi")).strip() if s.get("amfi") else None
            asset_id = isin or (f"AMFI:{amfi}" if amfi else None)
            val = s.get("valuation") or {}
            txns = [dict(t) for t in (s.get("transactions") or [])]
            any_txn = any_txn or bool(txns)
            part = _Part(name, isin, amfi, s.get("type"), _f(s.get("open")) or 0.0,
                         _f(s.get("close")) or 0.0, _f(val.get("value")), _d(val.get("date")), txns)
            if asset_id is None:
                cas.warnings.append(
                    f"{name}: no ISIN or AMFI code on the statement, so this scheme was skipped "
                    f"and is not part of the portfolio.")
                continue
            groups.setdefault(asset_id, []).append(part)

    summary = str(data.get("cas_type") or "").upper() == "SUMMARY" or not any_txn
    cas.statement_type = "SUMMARY" if summary else "DETAILED"
    if summary:
        cas.warnings.append("This is a summary CAS, so it gives holdings only and XIRR is unavailable. "
                            "Upload a detailed CAS from inception to see returns.")

    for asset_id, parts in groups.items():
        _build_scheme(cas, asset_id, parts, summary)
    return cas


def _build_scheme(cas: ParsedCas, asset_id: str, parts: list[_Part], summary: bool) -> None:
    first = parts[0]
    name = first.name
    opening = sum(p.opening for p in parts)
    closing = sum(p.closing for p in parts)
    values = [p.value for p in parts if p.value is not None]
    value = sum(values) if values else None
    val_dates = [p.val_date for p in parts if p.val_date]
    if val_dates:
        cas.as_of_date = max(val_dates + ([cas.as_of_date] if cas.as_of_date else []))

    # Unit check per folio: opening + transaction units must equal closing units.
    unit_ok = True
    calc_total = 0.0
    for p in parts:
        calc = p.opening + sum(_f(t.get("units")) or 0.0 for t in p.txns)
        calc_total += calc
        if not summary and abs(calc - p.closing) > UNIT_TOL:
            unit_ok = False

    if summary:
        xirr_ok, xirr_reason = False, "Summary CAS has no transaction history. Upload a detailed CAS from inception."
    elif abs(opening) > UNIT_TOL:
        xirr_ok = False
        xirr_reason = (f"Opening balance of {opening:.3f} units means history before the statement "
                       f"start is missing, so XIRR is skipped for this scheme.")
        cas.warnings.append(f"{name}: {xirr_reason}")
    elif not unit_ok:
        xirr_ok = False
        xirr_reason = (f"Opening units plus transactions ({calc_total:.3f}) do not match closing units "
                       f"({closing:.3f}), so XIRR is skipped for this scheme.")
        cas.warnings.append(f"{name}: {xirr_reason}")
    else:
        xirr_ok, xirr_reason = True, None

    # ---- map transactions
    mapped: list[dict] = []
    taxes: list[dict] = []
    idx = 0
    for p in parts:
        for t in p.txns:
            idx += 1
            ttype, d = _t(t.get("type")), _d(t.get("date"))
            units, amount, nav = _f(t.get("units")), _f(t.get("amount")), _f(t.get("nav"))
            if d is None:
                cas.warnings.append(f"{name}: skipped a {ttype or 'transaction'} with an unreadable date.")
                continue
            if ttype in TAX_TYPES:
                taxes.append({"type": ttype, "date": d, "amount": abs(amount or 0.0)})
                continue
            kind = None
            if ttype in BUY_TYPES:
                kind = "BUY"
            elif ttype in SELL_TYPES:
                kind = "SELL"
            elif ttype == "DIVIDEND_PAYOUT":
                kind = "DIVIDEND"
            elif ttype == "DIVIDEND_REINVESTMENT":
                kind = "BONUS"
            elif ttype == "REVERSAL" and units:
                kind = "SELL" if units < 0 else "BUY"
            if kind is None:
                cas.warnings.append(f"{name}: ignored a {ttype or 'UNKNOWN'} entry on {d.isoformat()}; "
                                    f"units may not reconcile.")
                continue
            if kind != "DIVIDEND" and not units:
                cas.warnings.append(f"{name}: skipped a {ttype} on {d.isoformat()} with no units.")
                continue
            if kind in ("BUY", "SELL", "DIVIDEND") and not amount:
                cas.warnings.append(f"{name}: skipped a {ttype} on {d.isoformat()} with no amount.")
                continue
            mapped.append({
                "idx": idx, "kind": kind, "date": d, "charges": 0.0,
                "quantity": abs(units) if units else None,
                "price": nav if kind in ("BUY", "SELL", "BONUS") else None,
                "amount": 0.0 if kind == "BONUS" else abs(amount),
            })

    for tax in taxes:  # fold STT / TDS into the same-day redemption (else dividend)
        if tax["type"] not in FOLDED_TAX_TYPES:
            continue  # stamp duty: informational
        for want in ("SELL", "DIVIDEND"):
            target = next((m for m in mapped if m["date"] == tax["date"] and m["kind"] == want), None)
            if target:
                target["charges"] += tax["amount"]
                break
        else:
            cas.warnings.append(f"{name}: a {tax['type']} line on {tax['date'].isoformat()} had no matching "
                                f"transaction that day and was dropped.")

    mapped.sort(key=lambda m: (m["date"], _TYPE_ORDER[m["kind"]], m["idx"]))
    for m in mapped:
        cas.transactions.append(ParsedTransaction(
            row=0, asset_id=asset_id, txn_date=m["date"], txn_type=m["kind"], quantity=m["quantity"],
            price=m["price"], charges=round(m["charges"], 6), amount=round(m["amount"], 6), source="CAS"))

    # ---- FIFO cost, only when history is complete
    cost = None
    if xirr_ok:
        book, ok = FifoBook(), True
        for m in mapped:
            if m["kind"] == "BUY":
                book.add(m["date"], m["quantity"], m["amount"])  # stamp duty already inside amount
            elif m["kind"] == "BONUS":
                book.add(m["date"], m["quantity"], 0.0)
            elif m["kind"] == "SELL":
                try:
                    book.sell(m["quantity"])
                except ValueError:
                    ok = False
                    break
        cost = round(book.cost, 4) if ok else None

    supported, reason = classify_scheme(name, first.stype)
    cas.assets[asset_id] = AssetInfo(asset_id, None, None, first.isin, kind="MF",
                                     amfi_code=first.amfi, name=name)
    # Closed positions (quantity 0) are kept so their flags and realised flows survive.
    is_open = closing > UNIT_TOL
    cas.holdings.append(HoldingPosition(
        asset_id=asset_id, symbol=name, exchange=None, isin=first.isin,
        quantity=round(closing, 6) if is_open else 0.0,
        cost=cost if is_open else (0.0 if xirr_ok else None), value=value if is_open else 0.0,
        supported=supported, reason=reason, xirr_available=xirr_ok, xirr_reason=xirr_reason))
