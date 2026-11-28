"""SQLAlchemy 2.0 models. Money is Float for this POC (not for production accounting)."""
from __future__ import annotations

import uuid
import datetime as dt

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _uuid4() -> str:
    return str(uuid.uuid4())


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Portfolio(Base):
    __tablename__ = "portfolios"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid4)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_now)
    data_version: Mapped[int] = mapped_column(Integer, default=1)
    as_of_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)  # set once prices load (Phase 3)


class Asset(Base):
    __tablename__ = "assets"
    asset_id: Mapped[str] = mapped_column(String, primary_key=True)  # ISIN, else NSE:SYMBOL / BSE:CODE
    kind: Mapped[str] = mapped_column(String(5))  # STOCK / MF
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    ticker: Mapped[str | None] = mapped_column(String, nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(3), nullable=True)  # added to spec: NSE/BSE
    amfi_code: Mapped[str | None] = mapped_column(String, nullable=True)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    sector: Mapped[str | None] = mapped_column(String, nullable=True)
    category: Mapped[str | None] = mapped_column(String, nullable=True)
    benchmark: Mapped[str | None] = mapped_column(String, nullable=True)


class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)  # surrogate key
    portfolio_id: Mapped[str] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    asset_id: Mapped[str] = mapped_column(String)
    txn_date: Mapped[dt.date] = mapped_column(Date)
    txn_type: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    charges: Mapped[float] = mapped_column(Float, default=0.0)
    amount: Mapped[float] = mapped_column(Float, default=0.0)  # gross, always >= 0; sign applied in returns
    source: Mapped[str] = mapped_column(String(3))  # CSV / CAS


class Holding(Base):
    __tablename__ = "holdings"
    portfolio_id: Mapped[str] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), primary_key=True)
    asset_id: Mapped[str] = mapped_column(String, primary_key=True)
    quantity: Mapped[float] = mapped_column(Float)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)  # NULL when unknown (CAS opening balance)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)       # needs prices (Phase 3)
    supported: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # NULL = not yet evaluated
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    xirr_available: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # added to spec (CAS funds)
    xirr_reason: Mapped[str | None] = mapped_column(Text, nullable=True)       # added to spec


class Price(Base):
    __tablename__ = "prices"
    asset_id: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    close: Mapped[float] = mapped_column(Float)
    adj_close: Mapped[float | None] = mapped_column(Float, nullable=True)


class BenchmarkValue(Base):
    __tablename__ = "benchmark_values"
    index_name: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    tri: Mapped[float] = mapped_column(Float)


class MetricsCache(Base):
    __tablename__ = "metrics_cache"
    portfolio_id: Mapped[str] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), primary_key=True)
    metric: Mapped[str] = mapped_column(String, primary_key=True)
    params_hash: Mapped[str] = mapped_column(String, primary_key=True)
    data_version: Mapped[int] = mapped_column(Integer)
    market_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    config_version: Mapped[int] = mapped_column(Integer)
    json: Mapped[str] = mapped_column(Text)


class InsightsCache(Base):
    __tablename__ = "insights_cache"
    portfolio_id: Mapped[str] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), primary_key=True)
    input_hash: Mapped[str] = mapped_column(String, primary_key=True)
    prompt_version: Mapped[str] = mapped_column(String, primary_key=True)
    json: Mapped[str] = mapped_column(Text)


class ChatLog(Base):
    __tablename__ = "chat_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[str] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime, default=_now)
    question: Mapped[str] = mapped_column(Text)
    tools_used: Mapped[str | None] = mapped_column(Text, nullable=True)
    answer: Mapped[str] = mapped_column(Text)
    guardrail_pass: Mapped[bool] = mapped_column(Boolean)
