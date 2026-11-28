"""API tests (FastAPI TestClient, file-backed SQLite, synthetic market data, fake casparser).
Needs: fastapi, httpx, python-multipart, SQLAlchemy."""
import sys
import types
import uuid
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.app import create_app
from app.data.benchmarks import store_benchmark
from app.data.errors import DataLoadError
from app.data.service import Fetchers
from app.db import models as m

FIX = Path(__file__).parent / "fixtures"
END = date(2024, 6, 28)

NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Alpha Mutual Fund

100001;INF000000001;-;Alpha Bluechip Fund - Direct Plan - Growth;150.0;28-Jun-2024
"""


def walk(seed, start="2023-01-02", base=100.0):
    idx = pd.bdate_range(start, END)
    close = base * np.cumprod(1 + np.random.default_rng(seed).normal(0.0004, 0.012, len(idx)))
    return pd.DataFrame({"date": [d.date() for d in idx], "close": close, "adj_close": close})


def fake_stock(ticker, years):
    if ticker == "500325.BO":
        raise DataLoadError("unknown symbol")
    return walk(sum(ord(c) for c in ticker))


FETCHERS = Fetchers(stock_history=fake_stock, mf_history=lambda code: walk(int(code)),
                    amfi_navall=lambda: NAVALL)


@pytest.fixture
def client(tmp_path):
    app = create_app(database_url=f"sqlite:///{tmp_path / 'api.db'}", fetchers=FETCHERS,
                     offline=False, load_reference_data=False, llm=None,
                     amfi_cache_file=str(tmp_path / 'navall.txt'))
    tri = walk(99, start="2022-06-01", base=30000.0)
    with app.state.session_factory() as s:
        for name in ("NIFTY500", "NIFTY50"):
            store_benchmark(s, name, pd.Series(tri["close"].to_numpy(), index=tri["date"]))
        s.commit()
    with TestClient(app) as c:
        c.app_state = app.state
        yield c


def csv_file(name="good_ledger.csv"):
    return {"csv": (name, (FIX / name).read_bytes(), "text/csv")}


def upload(client, **extra):
    return client.post("/v1/portfolios", files=csv_file(), **extra)


def error_shape(body):
    assert set(body) == {"error", "row", "message"}


# --------------------------------------------------------------------- basics

def test_template_download(client):
    r = client.get("/v1/template.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.startswith("txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount")


def test_create_portfolio_from_csv(client):
    r = upload(client)
    assert r.status_code == 201
    body = r.json()
    assert str(uuid.UUID(body["portfolio_id"], version=4)) == body["portfolio_id"]
    assert len(body["holdings"]) == 3
    assert [h["name"] for h in body["unsupported"]] == ["500325"]
    assert "No price history" in body["unsupported"][0]["reason"]
    assert any("500325" in w for w in body["warnings"])


@pytest.mark.parametrize("fname, status, message", [
    ("bad_missing_column.csv", 422, "Column txn_type is missing. Download the template."),
    ("bad_price.csv", 422, "Row 7: price must be a number above 0."),
    ("bad_oversell.csv", 422, "Row 4: selling 15 INFY but only 10 held on that date."),
])
def test_bad_files_return_422_with_error_row_message(client, fname, status, message):
    r = client.post("/v1/portfolios", files=csv_file(fname))
    assert r.status_code == status
    body = r.json()
    error_shape(body)
    assert body["message"] == message
    if message.startswith("Row"):
        assert body["row"] == int(message.split(":")[0].split()[1])
    with client.app_state.session_factory() as s:       # nothing was stored for a rejected upload
        assert s.scalar(select(func.count()).select_from(m.Portfolio)) == 0


def test_no_file_and_missing_password(client):
    r = client.post("/v1/portfolios")
    assert r.status_code == 422
    error_shape(r.json())
    r = client.post("/v1/portfolios", files={"cas": ("cas.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert r.status_code == 422 and r.json()["error"] == "missing_password"


# ------------------------------------------------------------------------ CAS

def _fake_casparser(result=None, raises=None):
    mod = types.ModuleType("casparser")

    def read_cas_pdf(path, password, output="dict"):
        if raises:
            raise raises
        return result
    mod.read_cas_pdf = read_cas_pdf
    sys.modules["casparser"] = mod


CAS = {"cas_type": "DETAILED", "folios": [{"folio": "X", "PAN": "ABCDE1234F", "schemes": [{
    "scheme": "Alpha Bluechip Fund", "isin": "INF000000001", "amfi": None, "type": "EQUITY", "open": 0, "close": 10.0,
    "valuation": {"date": END, "value": 1500},
    "transactions": [{"date": date(2023, 1, 2), "type": "PURCHASE", "units": 10.0, "amount": 1000, "nav": 100}]}]}]}


def test_wrong_cas_password_message(client):
    class IncorrectPasswordError(Exception):
        pass
    _fake_casparser(raises=IncorrectPasswordError())
    r = client.post("/v1/portfolios", files={"cas": ("cas.pdf", b"%PDF-1.4 x", "application/pdf")},
                    data={"cas_password": "hunter2"})
    assert r.status_code == 422 and r.json()["message"] == "Could not open the PDF. Check the CAS password."
    assert "hunter2" not in r.text


def test_csv_plus_cas_merge_and_put_replaces_only_one_type(client):
    _fake_casparser(result=CAS)
    r = client.post("/v1/portfolios", files={**csv_file(), "cas": ("cas.pdf", b"%PDF-1.4 x", "application/pdf")},
                    data={"cas_password": "pw"})
    assert r.status_code == 201
    body = r.json()
    kinds = sorted(h["kind"] for h in body["holdings"])
    assert kinds == ["MF", "STOCK", "STOCK", "STOCK"]
    fund = [h for h in body["holdings"] if h["kind"] == "MF"][0]
    assert fund["value"] == 1500.0 and fund["supported"] is True          # 10 units x AMFI NAV 150
    assert "ABCDE1234F" not in r.text and "FOLIO" not in r.text
    pid = body["portfolio_id"]

    small = b"txn_date,symbol,exchange,isin,txn_type,quantity,price,charges,amount\n2023-01-10,INFY,NSE,,BUY,5,1500,0,\n"
    r = client.put(f"/v1/portfolios/{pid}/files", files={"csv": ("small.csv", small, "text/csv")})
    assert r.status_code == 200
    kinds = sorted(h["kind"] for h in r.json()["holdings"])
    assert kinds == ["MF", "STOCK"]                                       # stocks replaced, fund kept


# ---------------------------------------------------------------------- reads

def test_all_read_endpoints(client):
    pid = upload(client).json()["portfolio_id"]
    base = f"/v1/portfolios/{pid}"

    s = client.get(f"{base}/summary").json()
    assert s["portfolio_id"] == pid and s["as_of"] == "2024-06-28" and s["counts"]["stocks"] == 3
    assert s["performance"]["status"] == "ok"

    c = client.get(f"{base}/concentration").json()
    assert c["effective_holdings"] > 1 and c["largest_stock"]["weight"] <= 1.0
    assert c["coverage"]["unsupported"][0]["name"] == "500325"

    rk = client.get(f"{base}/risk").json()
    assert rk["status"] == "ok" and rk["label"].startswith("Back-test")
    assert rk["vol_ratio"] is not None

    h = client.get(f"{base}/health").json()
    assert 0 <= h["total"] <= 100 and h["band"] in ("Healthy", "Needs attention", "High risk")
    assert len(h["components"]) == 5 and all("explanation" in x for x in h["components"])

    f = client.get(f"{base}/flags").json()
    assert f["count"] == len(f["flags"]) and all("rule_id" in x for x in f["flags"])

    p = client.get(f"{base}/performance").json()
    assert p["benchmark"] == "NIFTY500" and p["portfolio"]["kind"] == "xirr"
    p2 = client.get(f"{base}/performance", params={"benchmark": "nifty50"}).json()
    assert p2["benchmark"] == "NIFTY50"
    p3 = client.get(f"{base}/performance", params={"benchmark": "CATEGORY"}).json()
    assert p3["benchmark"] == "CATEGORY"

    bad = client.get(f"{base}/performance", params={"benchmark": "SENSEX"})
    assert bad.status_code == 422 and bad.json()["error"] == "bad_benchmark"
    error_shape(bad.json())

    ins = client.get(f"{base}/insights").json()
    assert ins["source"] == "template" and 1 <= len(ins["insights"]) <= 5      # no LLM configured in tests


@pytest.mark.parametrize("suffix", ["summary", "health", "performance", "risk", "concentration", "flags", "insights"])
def test_unknown_and_malformed_ids_are_404(client, suffix):
    for pid in (str(uuid.uuid4()), "not-a-uuid"):
        r = client.get(f"/v1/portfolios/{pid}/{suffix}")
        assert r.status_code == 404
        error_shape(r.json())
        assert r.json()["error"] == "not_found"


# --------------------------------------------------------------------- delete

def test_delete_removes_everything(client):
    pid = upload(client).json()["portfolio_id"]
    client.get(f"/v1/portfolios/{pid}/health")             # populate caches too
    assert client.delete(f"/v1/portfolios/{pid}").status_code == 204
    assert client.get(f"/v1/portfolios/{pid}/summary").status_code == 404
    assert client.delete(f"/v1/portfolios/{pid}").status_code == 404
    with client.app_state.session_factory() as s:
        for model in (m.Portfolio, m.Transaction, m.Holding, m.MetricsCache, m.InsightsCache, m.ChatLog):
            assert s.scalar(select(func.count()).select_from(model)) == 0, model.__tablename__


def test_two_portfolios_are_independent(client):
    a = upload(client).json()["portfolio_id"]
    b = upload(client).json()["portfolio_id"]
    assert a != b
    client.delete(f"/v1/portfolios/{a}")
    assert client.get(f"/v1/portfolios/{b}/summary").status_code == 200
