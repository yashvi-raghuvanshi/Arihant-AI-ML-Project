"""CSV / Excel transaction-ledger parser with FIFO cost basis.

Row numbers in messages are spreadsheet-style: the header is row 1, the first
transaction is row 2, so users can find the row in Excel directly.

Privacy: file contents are never logged. Use parse_ledger_file(..., delete_after=True)
(or parse_ledger_bytes, which never touches disk) so raw files do not linger.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from app.config import limits
from app.parsers.errors import LedgerError
from app.parsers.fifo import EPS, FifoBook

TXN_TYPES = ("BUY", "SELL", "DIVIDEND", "BONUS", "SPLIT")
REQUIRED_COLUMNS = ("txn_date", "symbol", "txn_type", "quantity", "price")
OPTIONAL_COLUMNS = ("exchange", "isin", "charges", "amount")
# Same-day processing order: acquisitions first, then dividends, then sells.
_TYPE_ORDER = {"BUY": 0, "BONUS": 0, "SPLIT": 0, "DIVIDEND": 1, "SELL": 2}

_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})( 00:00:00)?$")  # 2nd form = Excel date cell
_SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-._]*$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


@dataclass(frozen=True)
class LedgerRow:
    row: int
    txn_date: date
    symbol: str
    exchange: str
    isin: str | None
    txn_type: str
    quantity: float | None
    price: float | None
    charges: float
    amount: float | None


@dataclass
class ParsedTransaction:
    row: int
    asset_id: str
    txn_date: date
    txn_type: str
    quantity: float | None
    price: float | None
    charges: float
    amount: float  # gross: qty*price for BUY/SELL, total for DIVIDEND, 0 for BONUS/SPLIT
    source: str = "CSV"


@dataclass
class AssetInfo:
    asset_id: str
    ticker: str | None
    exchange: str | None
    isin: str | None
    kind: str = "STOCK"  # STOCK / MF
    amfi_code: str | None = None
    name: str | None = None  # CSV stocks: filled from the ticker below


@dataclass
class HoldingPosition:
    asset_id: str
    symbol: str  # stock ticker, or scheme name for funds
    exchange: str | None
    isin: str | None
    quantity: float
    cost: float | None  # FIFO cost of units still held, charges included; None if unknown
    # Filled by the CAS parser (None for CSV holdings):
    value: float | None = None
    supported: bool | None = None
    reason: str | None = None
    xirr_available: bool | None = None
    xirr_reason: str | None = None


@dataclass
class ParsedLedger:
    transactions: list[ParsedTransaction] = field(default_factory=list)
    assets: dict[str, AssetInfo] = field(default_factory=dict)
    holdings: list[HoldingPosition] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- public API

def get_template_csv() -> str:
    return (Path(__file__).parent / "template.csv").read_text(encoding="utf-8")


def parse_ledger_file(path: str | Path, delete_after: bool = False) -> ParsedLedger:
    """Parse a file on disk. With delete_after=True the raw file is always removed."""
    p = Path(path)
    try:
        max_bytes, _ = limits()
        if p.stat().st_size > max_bytes:
            raise _too_large()
        return parse_ledger_bytes(p.read_bytes(), p.name)
    finally:
        if delete_after:
            p.unlink(missing_ok=True)


def parse_ledger_bytes(data: bytes, filename: str) -> ParsedLedger:
    max_bytes, max_rows = limits()
    if len(data) > max_bytes:
        raise _too_large()
    df = _read_table(data, filename)
    if len(df) > max_rows:
        raise LedgerError("too_many_rows", f"File has more than {max_rows:,} rows.")
    rows = _validate_rows(df)
    if not rows:
        raise LedgerError("empty_file", "The file has no transactions.")
    return _build_ledger(rows)


# ------------------------------------------------------------------- reading

def _too_large() -> LedgerError:
    max_bytes, _ = limits()
    return LedgerError("file_too_large", f"File is larger than {max_bytes // (1024 * 1024)} MB.")


def _read_table(data: bytes, filename: str) -> pd.DataFrame:
    ext = Path(filename).suffix.lower()
    if ext not in (".csv", ".xlsx"):
        raise LedgerError("unsupported_file", "Unsupported file type. Upload a .csv or .xlsx file.")
    try:
        if ext == ".csv":
            df = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False,
                             encoding="utf-8-sig", skipinitialspace=True)
        else:
            df = pd.read_excel(io.BytesIO(data), dtype=str, keep_default_na=False, engine="openpyxl")
    except pd.errors.EmptyDataError:
        raise LedgerError("empty_file", "The file has no transactions.") from None
    except Exception:
        raise LedgerError("unreadable_file",
                          "Could not read the file. Check that it is a valid CSV or Excel file.") from None
    df.columns = [str(c).strip().lower() for c in df.columns]
    for col in REQUIRED_COLUMNS:
        if col not in df.columns:
            raise LedgerError("missing_column", f"Column {col} is missing. Download the template.")
    return df


# ---------------------------------------------------------------- validation

def _num(text: str) -> float | None:
    t = text.replace(",", "").strip()
    if not t or "_" in t:  # float() would silently accept "1_0"
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _fmt(x: float) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".")


def _validate_rows(df: pd.DataFrame) -> list[LedgerRow]:
    today = date.today()
    out: list[LedgerRow] = []
    for idx in range(len(df)):
        raw = df.iloc[idx]
        r = idx + 2  # header is row 1

        def cell(col: str) -> str:
            return str(raw[col]).strip() if col in df.columns else ""

        if not any(cell(c) for c in df.columns):
            continue  # fully blank line

        def fail(error: str, msg: str) -> LedgerError:
            return LedgerError(error, f"Row {r}: {msg}", r)

        m = _DATE_RE.match(cell("txn_date"))
        d = None
        if m:
            try:
                d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
            except ValueError:
                d = None
        if d is None:
            raise fail("bad_date", "txn_date must be a real date in YYYY-MM-DD format.")
        if d > today:
            raise fail("future_date", "txn_date cannot be in the future.")

        symbol = cell("symbol").upper()
        if not symbol or not _SYMBOL_RE.match(symbol):
            raise fail("bad_symbol", "symbol is required and may only contain letters, digits, & - . characters.")

        exchange = (cell("exchange") or "NSE").upper()
        if exchange not in ("NSE", "BSE"):
            raise fail("bad_exchange", "exchange must be NSE or BSE.")

        isin = cell("isin").upper() or None
        if isin and not _ISIN_RE.match(isin):
            raise fail("bad_isin", "isin is not a valid 12-character ISIN.")

        txn_type = cell("txn_type").upper()
        if txn_type not in TXN_TYPES:
            raise fail("bad_txn_type", f"txn_type must be one of {', '.join(TXN_TYPES)}.")

        quantity = price = amount = None
        if txn_type in ("BUY", "SELL", "BONUS", "SPLIT"):
            quantity = _num(cell("quantity"))
            if quantity is None or quantity <= 0:
                raise fail("bad_quantity", "quantity must be a number above 0.")
        if txn_type in ("BUY", "SELL"):
            price = _num(cell("price"))
            if price is None or price <= 0:
                raise fail("bad_price", "price must be a number above 0.")
        if txn_type == "DIVIDEND":
            amount = _num(cell("amount"))
            if amount is None or amount <= 0:
                raise fail("bad_amount", "amount must be a number above 0 for a DIVIDEND.")

        charges = 0.0
        if cell("charges"):
            charges = _num(cell("charges"))
            if charges is None or charges < 0:
                raise fail("bad_charges", "charges must be a number of 0 or more.")
        if txn_type not in ("BUY", "SELL"):
            charges = 0.0

        out.append(LedgerRow(r, d, symbol, exchange, isin, txn_type, quantity, price, charges, amount))
    return out


# ------------------------------------------------------------ build + FIFO

def _build_ledger(rows: list[LedgerRow]) -> ParsedLedger:
    # One ISIN per (exchange, symbol); rows without an ISIN inherit it from other rows.
    isin_of: dict[tuple[str, str], str] = {}
    for lr in rows:
        if lr.isin:
            key = (lr.exchange, lr.symbol)
            if isin_of.setdefault(key, lr.isin) != lr.isin:
                raise LedgerError(
                    "conflicting_isin",
                    f"Row {lr.row}: {lr.symbol} has two different ISINs ({isin_of[key]} and {lr.isin}).",
                    lr.row,
                )

    def asset_id_of(lr: LedgerRow) -> str:
        return isin_of.get((lr.exchange, lr.symbol)) or f"{lr.exchange}:{lr.symbol}"

    ledger = ParsedLedger()

    # Exact duplicates: keep both, warn.
    seen: dict[tuple, int] = {}
    for lr in rows:
        key = (lr.txn_date, lr.symbol, lr.exchange, lr.isin, lr.txn_type,
               lr.quantity, lr.price, lr.charges, lr.amount)
        if key in seen:
            ledger.warnings.append(f"Row {lr.row} is an exact duplicate of row {seen[key]}. Both were kept.")
        else:
            seen[key] = lr.row

    books: dict[str, FifoBook] = {}
    ordered = sorted(enumerate(rows), key=lambda t: (t[1].txn_date, _TYPE_ORDER[t[1].txn_type], t[0]))
    for _, lr in ordered:
        aid = asset_id_of(lr)
        info = ledger.assets.get(aid)
        if info is None:
            ledger.assets[aid] = AssetInfo(aid, lr.symbol, lr.exchange, isin_of.get((lr.exchange, lr.symbol)),
                                           name=lr.symbol)
        elif info.exchange == "BSE" and lr.exchange == "NSE":
            info.ticker, info.exchange = lr.symbol, "NSE"  # prefer the NSE listing
        book = books.setdefault(aid, FifoBook())

        if lr.txn_type == "BUY":
            gross = lr.quantity * lr.price
            book.add(lr.txn_date, lr.quantity, gross + lr.charges)
        elif lr.txn_type in ("BONUS", "SPLIT"):
            gross = 0.0
            book.add(lr.txn_date, lr.quantity, 0.0)
        elif lr.txn_type == "SELL":
            held = book.quantity
            if lr.quantity > held + EPS:
                raise LedgerError(
                    "oversell",
                    f"Row {lr.row}: selling {_fmt(lr.quantity)} {lr.symbol} but only {_fmt(held)} held on that date.",
                    lr.row,
                )
            book.sell(lr.quantity)
            gross = lr.quantity * lr.price
        else:  # DIVIDEND
            gross = lr.amount
            if book.quantity <= EPS:
                ledger.warnings.append(
                    f"Row {lr.row}: dividend on {lr.symbol} but no shares were held on that date.")

        ledger.transactions.append(ParsedTransaction(
            row=lr.row, asset_id=aid, txn_date=lr.txn_date, txn_type=lr.txn_type,
            quantity=lr.quantity, price=lr.price, charges=lr.charges, amount=round(gross, 6)))

    # Closed positions (quantity 0) are kept: later phases need them for realised returns.
    for aid, book in books.items():
        info = ledger.assets[aid]
        qty = round(book.quantity, 6) if book.quantity > EPS else 0.0
        ledger.holdings.append(HoldingPosition(
            aid, info.ticker, info.exchange, info.isin, qty, round(book.cost, 4) if qty else 0.0))
    return ledger
