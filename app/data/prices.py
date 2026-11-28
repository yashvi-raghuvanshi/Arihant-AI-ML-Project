"""Stock prices: yfinance download (injectable), canonical DataFrame, SQLite cache.

Canonical history frame: columns [date, close, adj_close]; date = datetime.date; ascending.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.data.errors import DataLoadError
from app.db import models as m

CANON = ["date", "close", "adj_close"]


def yf_ticker(symbol: str, exchange: str | None) -> str:
    return f"{symbol}.{'BO' if (exchange or 'NSE').upper() == 'BSE' else 'NS'}"


def normalise_history(df: pd.DataFrame) -> pd.DataFrame:
    """Accepts yfinance-style (DatetimeIndex, 'Close', 'Adj Close') or already-canonical frames."""
    if df is None or len(df) == 0:
        raise DataLoadError("empty price history")
    cols = {str(c).strip().lower().replace(" ", "_"): c for c in df.columns}
    if "date" in cols:
        dates = pd.to_datetime(df[cols["date"]])
    else:
        dates = pd.to_datetime(df.index)
    dates = pd.DatetimeIndex(dates).tz_localize(None) if getattr(dates, "tz", None) else pd.DatetimeIndex(dates)
    if "close" not in cols:
        raise DataLoadError("price history has no close column")
    close = pd.to_numeric(df[cols["close"]].to_numpy(), errors="coerce")
    adj = pd.to_numeric(df[cols["adj_close"]].to_numpy(), errors="coerce") if "adj_close" in cols else close
    out = pd.DataFrame({"date": [d.date() for d in dates], "close": close, "adj_close": adj})
    out["adj_close"] = out["adj_close"].fillna(out["close"])
    out = out.dropna(subset=["close"]).drop_duplicates("date", keep="last").sort_values("date")
    if out.empty:
        raise DataLoadError("price history has no usable rows")
    return out.reset_index(drop=True)[CANON]


def fetch_stock_history_yf(ticker: str, years: int = 3) -> pd.DataFrame:
    """Network call (yfinance). Raises DataLoadError on any failure."""
    try:
        import yfinance as yf
    except ImportError:
        raise DataLoadError("yfinance is not installed") from None
    try:
        raw = yf.Ticker(ticker).history(period=f"{years}y", auto_adjust=False)
    except Exception as exc:
        raise DataLoadError(f"price download failed ({type(exc).__name__})") from None
    return normalise_history(raw)


# ----------------------------------------------------------------- SQLite cache

def store_prices(session: Session, asset_id: str, df: pd.DataFrame) -> None:
    """Replace the asset's cached history (adjusted closes change retroactively)."""
    session.execute(delete(m.Price).where(m.Price.asset_id == asset_id))
    session.add_all(m.Price(asset_id=asset_id, date=r.date, close=float(r.close), adj_close=float(r.adj_close))
                    for r in df.itertuples(index=False))
    session.flush()


def load_prices(session: Session, asset_id: str) -> pd.DataFrame:
    rows = session.execute(select(m.Price.date, m.Price.close, m.Price.adj_close)
                           .where(m.Price.asset_id == asset_id).order_by(m.Price.date)).all()
    return pd.DataFrame(rows, columns=CANON)


def latest_price(session: Session, asset_id: str) -> tuple[date, float] | None:
    row = session.execute(select(m.Price.date, m.Price.close).where(m.Price.asset_id == asset_id)
                          .order_by(m.Price.date.desc()).limit(1)).first()
    return (row[0], float(row[1])) if row else None
