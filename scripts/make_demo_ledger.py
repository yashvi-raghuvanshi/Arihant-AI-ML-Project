"""Builds data/samples/demo_ledger.csv from the prices already cached by scripts/download_demo_data.py.
Prices are REAL closes from your local database, so the demo's XIRR and risk numbers are meaningful.
The mix is deliberately concentrated (banks ~62%) so the flags and score have something to show.

    python scripts/make_demo_ledger.py            # run from the project folder, venv active
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import ROOT                       # noqa: E402
from app.data.prices import load_prices          # noqa: E402
from app.db.session import get_engine, make_session_factory  # noqa: E402

BUDGET = 1_000_000                                # rupees, first purchase day
TARGET = {"HDFCBANK": .30, "ICICIBANK": .20, "SBIN": .12, "RELIANCE": .10, "TCS": .08,
          "INFY": .08, "ITC": .05, "LT": .04, "BHARTIARTL": .03}
FIRST_BUY, TOP_UP, PART_SELL = date(2024, 3, 4), date(2025, 2, 3), date(2025, 9, 1)


def px_on_or_after(df, d):
    hit = df[df["date"] >= d]
    return (None, None) if hit.empty else (hit.iloc[0]["date"], float(hit.iloc[0]["close"]))


def main() -> None:
    rows, held = [], {}
    with make_session_factory(get_engine())() as s:
        for sym, w in TARGET.items():
            df = load_prices(s, f"NSE:{sym}")
            if df.empty:
                print(f"! no cached prices for {sym}; run scripts/download_demo_data.py first")
                continue
            d, p = px_on_or_after(df, FIRST_BUY)
            if d is None:
                continue
            q = max(1, round(BUDGET * w / p))
            held[sym] = q
            rows.append((d, sym, "BUY", q, p))
            if sym == "HDFCBANK":                  # a top-up, so the cash-flow history is not a single day
                d2, p2 = px_on_or_after(df, TOP_UP)
                if d2:
                    q2 = max(1, round(100_000 / p2)); held[sym] += q2; rows.append((d2, sym, "BUY", q2, p2))
            if sym == "ITC":                       # a partial sale, to show sells in XIRR
                d3, p3 = px_on_or_after(df, PART_SELL)
                if d3:
                    q3 = max(1, held[sym] // 5); held[sym] -= q3; rows.append((d3, sym, "SELL", q3, p3))
    if not rows:
        sys.exit("No prices found. Run: python scripts/download_demo_data.py")
    rows.sort(key=lambda r: (r[0], r[1]))
    out = ROOT / "data" / "samples" / "demo_ledger.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount\n")
        for d, sym, t, q, p in rows:
            fh.write(f"{d},{sym},NSE,,{t},{q},{p:.2f},0,\n")
    print(f"Wrote {len(rows)} transactions to {out}")


if __name__ == "__main__":
    main()