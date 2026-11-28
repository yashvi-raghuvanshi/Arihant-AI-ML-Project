"""Thin client for the FastAPI backend (HTTP). The dashboard never touches the database or the LLM."""
import os

import requests

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = 120   # an upload fetches market data


class ApiFailure(Exception):
    def __init__(self, message: str, error: str = "error", row=None, status: int = 0):
        super().__init__(message)
        self.message, self.error, self.row, self.status = message, error, row, status


def _check(r: requests.Response):
    if r.status_code >= 400:
        try:
            body = r.json()
            raise ApiFailure(body.get("message", r.text), body.get("error", "error"), body.get("row"), r.status_code)
        except ValueError:
            raise ApiFailure(r.text[:200] or "Request failed", status=r.status_code) from None
    return r


def _call(fn, *a, **kw):
    try:
        return _check(fn(*a, timeout=TIMEOUT, **kw))
    except requests.ConnectionError:
        raise ApiFailure(f"Cannot reach the API at {API_URL}. Start it with: "
                         f"uvicorn app.main:app --host 127.0.0.1 --port 8000") from None


def template_csv() -> bytes:
    return _call(requests.get, f"{API_URL}/v1/template.csv").content


def _files(csv, cas):
    files = {}
    if csv:
        files["csv"] = (csv.name, csv.getvalue(), "text/csv")
    if cas:
        files["cas"] = (cas.name, cas.getvalue(), "application/pdf")
    return files


def create_portfolio(csv, cas, password):
    data = {"cas_password": password} if (cas and password) else None
    return _call(requests.post, f"{API_URL}/v1/portfolios", files=_files(csv, cas), data=data).json()


def replace_files(pid, csv, cas, password):
    data = {"cas_password": password} if (cas and password) else None
    return _call(requests.put, f"{API_URL}/v1/portfolios/{pid}/files", files=_files(csv, cas), data=data).json()


def get(pid: str, what: str, **params):
    return _call(requests.get, f"{API_URL}/v1/portfolios/{pid}/{what}", params=params or None).json()


def delete_portfolio(pid: str) -> None:
    _call(requests.delete, f"{API_URL}/v1/portfolios/{pid}")


def chat(pid: str, message: str, history: list[dict]) -> dict:
    return _call(requests.post, f"{API_URL}/v1/portfolios/{pid}/chat",
                 json={"message": message, "history": history}).json()
