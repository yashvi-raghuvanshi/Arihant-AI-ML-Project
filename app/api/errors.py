"""Every error leaves the API as 422/404/... with the body {error, row, message}."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.parsers.errors import LedgerError


class ApiError(Exception):
    def __init__(self, status_code: int, error: str, message: str, row: int | None = None):
        super().__init__(message)
        self.status_code, self.error, self.message, self.row = status_code, error, message, row


def _body(error: str, message: str, row: int | None = None) -> dict:
    return {"error": error, "row": row, "message": message}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content=_body(exc.error, exc.message, exc.row))

    @app.exception_handler(LedgerError)
    async def _ledger(_: Request, exc: LedgerError):
        return JSONResponse(status_code=422, content=exc.to_dict())

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):   # unknown routes, wrong methods
        error = "not_found" if exc.status_code == 404 else "http_error"
        return JSONResponse(status_code=exc.status_code, content=_body(error, str(exc.detail)))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", []) if x != "body")
        return JSONResponse(status_code=422, content=_body(
            "invalid_request", f"{where}: {first.get('msg', 'invalid request')}".strip(": ")))
