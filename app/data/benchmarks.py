"""Index total-return-index (TRI) series from manual niftyindices CSV exports.

File name = index name: data/benchmarks/NIFTY50.csv, NIFTY500.csv, "NIFTY MIDCAP 150.csv", ...
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.data.errors import DataLoadError
from app.db import models as m

_DATE_FORMATS = ("%d %b %Y", "%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d %B %Y")
_VALUE_HINTS = ("total returns", "total_returns", "tri", "close", "value")


def _parse_date(text: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    return None


def parse_tri_csv(source: str | Path) -> pd.Series:
    """Returns a TRI Series indexed by date (ascending). `source` is a path or CSV text."""
    try:
        text = Path(source).read_text(encoding="utf-8-sig") if "\n" not in str(source) else str(source)
        from io import StringIO
        df = pd.read_csv(StringIO(text), dtype=str, keep_default_na=False, skipinitialspace=True)
    except Exception:
        raise DataLoadError("could not read the TRI csv") from None
    cols = {str(c).strip().lower(): c for c in df.columns}
    date_col = next((c for k, c in cols.items() if "date" in k), None)
    val_col = next((c for hint in _VALUE_HINTS for k, c in cols.items() if hint in k and c != date_col), None)
    if date_col is None or val_col is None:
        raise DataLoadError("TRI csv needs a Date column and a Total Returns Index column")
    data = {}
    for d_raw, v_raw in zip(df[date_col], df[val_col]):
        d = _parse_date(str(d_raw))
        try:
            v = float(str(v_raw).replace(",", ""))
        except ValueError:
            continue
        if d is not None and v > 0:
            data[d] = v
    if not data:
        raise DataLoadError("TRI csv had no usable rows")
    return pd.Series(data).sort_index()


def store_benchmark(session: Session, index_name: str, series: pd.Series) -> None:
    session.execute(delete(m.BenchmarkValue).where(m.BenchmarkValue.index_name == index_name))
    session.add_all(m.BenchmarkValue(index_name=index_name, date=d, tri=float(v)) for d, v in series.items())
    session.flush()


def load_benchmark(session: Session, index_name: str) -> pd.Series:
    rows = session.execute(select(m.BenchmarkValue.date, m.BenchmarkValue.tri)
                           .where(m.BenchmarkValue.index_name == index_name)
                           .order_by(m.BenchmarkValue.date)).all()
    return pd.Series({d: v for d, v in rows}, dtype=float)


def import_benchmark_dir(session: Session, directory: str | Path) -> dict[str, str]:
    """Load every *.csv in the folder. Returns {index_name: 'ok: N rows to DATE' | 'error: ...'}."""
    report = {}
    for path in sorted(Path(directory).glob("*.csv")):
        name = path.stem.strip().upper()
        if name.startswith("IND_"):   # constituent lists are not TRI files
            continue
        try:
            series = parse_tri_csv(path)
            store_benchmark(session, name, series)
            report[name] = f"ok: {len(series)} rows to {series.index[-1]}"
        except DataLoadError as exc:
            report[name] = f"error: {exc}"
    session.commit()
    return report
