"""Pre-download demo market data so the demo works offline. Needs internet and `pip install yfinance`.

    python scripts/download_demo_data.py

Stores 3 years of prices/NAVs for the demo assets in config.yaml (SQLite), saves AMFI's NAV file
to data/cache/, and loads any TRI csv files found in data/benchmarks/. Nifty 500 and TRI csvs
are manual downloads from niftyindices.com (see README).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import ROOT, get_config  # noqa: E402
from app.data import navs, prices  # noqa: E402
from app.data.benchmarks import import_benchmark_dir  # noqa: E402
from app.data.errors import DataLoadError  # noqa: E402
from app.db import models as m  # noqa: E402
from app.db.session import get_engine, init_db, make_session_factory  # noqa: E402


def main() -> None:
    cfg = get_config()
    engine = get_engine()
    init_db(engine)
    with make_session_factory(engine)() as s:
        for sym in cfg["demo_assets"]["stocks"]:
            aid = f"NSE:{sym}"
            try:
                df = prices.fetch_stock_history_yf(prices.yf_ticker(sym, "NSE"), cfg["market_data"]["history_years"])
            except DataLoadError as exc:
                print(f"! {sym}: {exc}")
                continue
            if s.get(m.Asset, aid) is None:
                s.add(m.Asset(asset_id=aid, kind="STOCK", ticker=sym, exchange="NSE", name=sym))
            prices.store_prices(s, aid, df)
            print(f"ok {sym}: {len(df)} days to {df['date'].iloc[-1]}")
        s.commit()

        table = navs.load_amfi_table()
        if table is None:
            print("! AMFI NAV file unavailable; skipping funds")
        else:
            for words in cfg["demo_assets"]["funds"]:
                row = navs.search_scheme_by_words(table, words)
                if row is None:
                    print(f"! no AMFI scheme matches {words}")
                    continue
                code = str(row["amfi_code"])
                try:
                    df = navs.fetch_mf_history_mfapi(code)
                except DataLoadError as exc:
                    print(f"! {row['name']}: {exc}")
                    continue
                aid = row["isin_a"] or f"AMFI:{code}"
                if s.get(m.Asset, aid) is None:
                    s.add(m.Asset(asset_id=aid, kind="MF", isin=row["isin_a"], amfi_code=code,
                                  name=row["name"], category=row["category"]))
                prices.store_prices(s, aid, df)
                print(f"ok {row['name']} ({code}): {len(df)} days to {df['date'].iloc[-1]}")
            s.commit()

        for name, status in import_benchmark_dir(s, ROOT / cfg["market_data"]["benchmark_dir"]).items():
            print(f"TRI {name}: {status}")


if __name__ == "__main__":
    main()
