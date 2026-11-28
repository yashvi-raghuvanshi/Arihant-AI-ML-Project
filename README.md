# Portfolio Intelligence 

Upload a stock ledger (CSV/Excel) and/or a mutual fund CAS (PDF) to get a portfolio health score, returns (XIRR) against Nifty indexes, risk, concentration and fund-similarity checks, plus a chat that answers questions from your calculated numbers.

For education only. Not investment advice. Local use only.

## Run locally

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

uvicorn app.main:app --host 127.0.0.1 --port 8000   # terminal 1: API (docs at /docs)
streamlit run ui/Home.py                            # terminal 2: dashboard at http://localhost:8501
```

Run both commands from the repo root, with the virtual environment active.

## Setup notes

- **Market data (one-time):** put Nifty TRI files from niftyindices.com in `data/benchmarks/` (git-ignored). Name each file after its index, e.g. `NIFTY50.csv`, `NIFTY500.csv`, and add `ind_nifty500list.csv`. Then run `python scripts/download_demo_data.py` (needs internet) to cache demo assets for offline use.
- **Chat (optional):** set `GEMINI_API_KEY=...` in `.env`. Without a key, chat and insights fall back to template answers built on the same numbers.
- **Offline mode:** `PORTFOLIO_OFFLINE=1 uvicorn app.main:app --host 127.0.0.1` uses cached data only.

## How chat stays safe

- The LLM only picks from 8 fixed tools and explains their results. Python does every calculation.
- Holdings are replaced with aliases (`STOCK_A`, `FUND_B`) before anything reaches the LLM, and no rupee amounts or uploaded files are sent.
- Advice and what-if questions get a fixed refusal.
- Every number in a reply is checked against the calculated numbers, and a "Source numbers" table is shown under each answer.

## Tests

```bash
python -m pytest
python scripts/run_chat_eval.py --portfolio-id <id>   
```

