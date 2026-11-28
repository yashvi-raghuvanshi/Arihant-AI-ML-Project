from typing import Literal

from pydantic import BaseModel, Field


class HoldingOut(BaseModel):
    asset_id: str
    name: str
    kind: str                      # STOCK / MF
    quantity: float
    value: float | None = None
    weight: float | None = None    # share of total value
    supported: bool | None = None
    reason: str | None = None


class PortfolioCreated(BaseModel):
    portfolio_id: str
    holdings: list[HoldingOut]
    unsupported: list[HoldingOut]
    warnings: list[str]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=400)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)


class EvidenceRow(BaseModel):
    tool: str
    label: str
    value: float | str


class ChatResponse(BaseModel):
    answer: str
    tools_used: list[str]
    evidence: list[EvidenceRow]
    validated: bool
    source: str = "template"      # "llm" or "template"
    cached: bool = False
