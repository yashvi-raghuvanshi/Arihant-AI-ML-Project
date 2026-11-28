# NOTE: no `from __future__ import annotations` here: FastAPI resolves parameter types at import.
import os
import tempfile
import uuid
from pathlib import Path
from app.services.metrics import get_similarity

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.api.schemas import ChatRequest, ChatResponse, HoldingOut, PortfolioCreated
from app.config import cas_limit_bytes, limits
from app.data.service import enrich_portfolio
from app.db import models as m
from app.db.repository import (create_portfolio_from_ledger, delete_portfolio, replace_cas_ledger,
                               replace_csv_ledger)
from app.parsers.cas_parser import parse_cas_file
from app.parsers.csv_parser import ParsedLedger, get_template_csv, parse_ledger_bytes
from app.parsers.errors import LedgerError
from app.services.chat import answer_chat
from app.services.health import get_flags, get_health_score
from app.services.insights import get_insights
from app.services.metrics import (get_concentration, get_risk, get_summary, holdings_out)
from app.services.performance import BENCHMARK_CHOICES, get_performance

router = APIRouter(prefix="/v1")


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


def _portfolio(session: Session, portfolio_id: str) -> m.Portfolio:
    try:
        ok = uuid.UUID(portfolio_id).version == 4
    except ValueError:
        ok = False
    p = session.get(m.Portfolio, portfolio_id) if ok else None
    if p is None:
        raise ApiError(404, "not_found", "Portfolio not found.")
    return p


# ------------------------------------------------------------------ uploads

def _present(f: UploadFile | None):
    return f if (f is not None and f.filename) else None


def _read(f: UploadFile, max_bytes: int) -> bytes:
    data = f.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise LedgerError("file_too_large", f"File is larger than {max_bytes // (1024 * 1024)} MB.")
    return data


def _parse_uploads(csv: UploadFile | None, cas: UploadFile | None, password: str | None):
    """Parse everything before touching the database. Raw files are deleted in finally blocks and
    never leave this function; the CAS password is passed once and never stored or logged."""
    csv, cas = _present(csv), _present(cas)
    if csv is None and cas is None:
        raise ApiError(422, "no_file", "Upload a CSV ledger and/or a CAS PDF.")
    csv_ledger = cas_ledger = None
    if csv is not None:
        csv_ledger = parse_ledger_bytes(_read(csv, limits()[0]), csv.filename)   # memory only
    if cas is not None:
        if not password:
            raise ApiError(422, "missing_password", "The CAS password is required to open the PDF.")
        data = _read(cas, cas_limit_bytes())
        fd, path = tempfile.mkstemp(suffix=".pdf")   # casparser needs a file path; mode 0600
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            cas_ledger = parse_cas_file(path, password, delete_after=True)
        finally:
            Path(path).unlink(missing_ok=True)
    return csv_ledger, cas_ledger


def _ingest(request: Request, session: Session, portfolio_id: str | None, csv_ledger, cas_ledger):
    st = request.app.state
    warnings = list(csv_ledger.warnings if csv_ledger else []) + list(cas_ledger.warnings if cas_ledger else [])
    if portfolio_id is None:
        pid = create_portfolio_from_ledger(session, csv_ledger or ParsedLedger()).id
        if cas_ledger:
            replace_cas_ledger(session, pid, cas_ledger)
    else:
        pid = portfolio_id
        if csv_ledger:
            replace_csv_ledger(session, pid, csv_ledger)
        if cas_ledger:
            replace_cas_ledger(session, pid, cas_ledger)
    try:
        report = enrich_portfolio(session, pid, fetchers=st.fetchers, n500=st.n500, offline=st.offline,
                                  amfi_cache_file=st.amfi_cache_file)
        warnings += report.warnings
    except Exception as exc:   # never fail an upload because market data failed; never echo details
        session.rollback()
        warnings.append(f"Market data could not be loaded ({type(exc).__name__}); values may be missing.")
    try:   # core metrics at upload: value, weights, XIRR, concentration
        get_summary(session, pid)
        get_concentration(session, pid)
    except Exception as exc:
        session.rollback()
        warnings.append(f"Some metrics could not be computed yet ({type(exc).__name__}).")
    holdings = [HoldingOut(**h) for h in holdings_out(session, pid)]
    return PortfolioCreated(portfolio_id=pid, holdings=holdings,
                            unsupported=[h for h in holdings if h.supported is False or h.value is None],
                            warnings=warnings)


@router.post("/portfolios", status_code=201, response_model=PortfolioCreated)
def create_portfolio(request: Request, csv: UploadFile | None = File(None), cas: UploadFile | None = File(None),
                     cas_password: str | None = Form(None), session: Session = Depends(get_session)):
    csv_ledger, cas_ledger = _parse_uploads(csv, cas, cas_password)
    return _ingest(request, session, None, csv_ledger, cas_ledger)


@router.put("/portfolios/{portfolio_id}/files", response_model=PortfolioCreated)
def replace_files(portfolio_id: str, request: Request, csv: UploadFile | None = File(None),
                  cas: UploadFile | None = File(None), cas_password: str | None = Form(None),
                  session: Session = Depends(get_session)):
    """A new upload of one type replaces only that type (CSV = stocks, CAS = funds)."""
    _portfolio(session, portfolio_id)
    csv_ledger, cas_ledger = _parse_uploads(csv, cas, cas_password)
    return _ingest(request, session, portfolio_id, csv_ledger, cas_ledger)


# ------------------------------------------------------------------- reads

@router.get("/portfolios/{portfolio_id}/summary")
def summary(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_summary(session, portfolio_id)


@router.get("/portfolios/{portfolio_id}/health")
def health(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_health_score(session, portfolio_id)


@router.get("/portfolios/{portfolio_id}/performance")
def performance(portfolio_id: str, benchmark: str = Query("NIFTY500"), session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    if benchmark.upper() not in BENCHMARK_CHOICES:
        raise ApiError(422, "bad_benchmark", f"benchmark must be one of {', '.join(BENCHMARK_CHOICES)}.")
    return get_performance(session, portfolio_id, benchmark.upper())


@router.get("/portfolios/{portfolio_id}/risk")
def risk(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_risk(session, portfolio_id)


@router.get("/portfolios/{portfolio_id}/concentration")
def concentration(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_concentration(session, portfolio_id)

   # add to the existing imports

@router.get("/portfolios/{portfolio_id}/similarity")
def similarity(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_similarity(session, portfolio_id)

@router.get("/portfolios/{portfolio_id}/flags")
def flags(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_flags(session, portfolio_id)


@router.get("/portfolios/{portfolio_id}/insights")
def insights(portfolio_id: str, request: Request, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    return get_insights(session, portfolio_id, request.app.state.llm)


@router.post("/portfolios/{portfolio_id}/chat", response_model=ChatResponse)
def chat(portfolio_id: str, body: ChatRequest, request: Request, session: Session = Depends(get_session)):
    """Tool-calling chat. The portfolio id is injected by the backend; the LLM never sees or chooses it."""
    _portfolio(session, portfolio_id)
    st = request.app.state
    return answer_chat(session, portfolio_id, body.message, [t.model_dump() for t in body.history],
                       st.llm, st.limiter)


@router.delete("/portfolios/{portfolio_id}", status_code=204)
def delete(portfolio_id: str, session: Session = Depends(get_session)):
    _portfolio(session, portfolio_id)
    delete_portfolio(session, portfolio_id)
    return Response(status_code=204)


@router.get("/template.csv")
def template():
    return Response(content=get_template_csv(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="template.csv"'})
