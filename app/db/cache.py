"""metrics_cache helper. A cached value is valid only if data_version, market_date and
config_version all match the current ones; otherwise it is recomputed and overwritten."""
from __future__ import annotations

import hashlib
import json
from typing import Callable

from sqlalchemy.orm import Session

from app.config import config_version
from app.db import models as m


def params_hash(params: dict | None) -> str:
    return hashlib.sha256(json.dumps(params or {}, sort_keys=True, default=str).encode()).hexdigest()[:16]


def cached_metric(session: Session, portfolio_id: str, metric: str, params: dict | None,
                  compute: Callable[[], dict]) -> dict:
    """`compute` must return a JSON-serialisable dict. Hits and misses return the same shape."""
    portfolio = session.get(m.Portfolio, portfolio_id)
    if portfolio is None:
        raise KeyError(portfolio_id)
    key = (portfolio_id, metric, params_hash(params))
    row = session.get(m.MetricsCache, key)
    cfg_v = config_version()
    if (row and row.data_version == portfolio.data_version and row.market_date == portfolio.as_of_date
            and row.config_version == cfg_v):
        return json.loads(row.json)
    payload = json.dumps(compute(), default=str)
    if row is None:
        row = m.MetricsCache(portfolio_id=key[0], metric=key[1], params_hash=key[2])
        session.add(row)
    row.data_version, row.market_date, row.config_version, row.json = (
        portfolio.data_version, portfolio.as_of_date, cfg_v, payload)
    session.commit()
    return json.loads(payload)
