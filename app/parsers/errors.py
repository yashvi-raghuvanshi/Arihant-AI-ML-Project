"""Errors raised by parsers. The API maps these to 422 {error, row, message}."""
from __future__ import annotations


class LedgerError(Exception):
    def __init__(self, error: str, message: str, row: int | None = None):
        super().__init__(message)
        self.error = error
        self.row = row
        self.message = message

    def to_dict(self) -> dict:
        return {"error": self.error, "row": self.row, "message": self.message}
