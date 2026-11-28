"""LLM adapter. The rest of the app only sees LLMClient, so the provider can be swapped by writing
one more subclass. Provider errors (network, timeout, rate limit, bad key) all become LLMError,
which the chat layer answers with a template built from tool results."""
from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.config import get_config

log = logging.getLogger("llm")   # token counts only; never prompts, answers, names or numbers


class LLMError(Exception):
    pass


@dataclass
class ToolCall:
    name: str
    args: dict


@dataclass
class LLMResponse:
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: object = None            # provider-native model turn, passed back in history
    tokens_in: int = 0
    tokens_out: int = 0


class LLMClient(ABC):
    """messages: [{role: user|assistant|tool, text?, tool_calls?, raw?, name?, result?}]"""

    @abstractmethod
    def generate(self, system: str, messages: list[dict], tools: list[dict] | None,
                 max_tokens: int, json_mode: bool = False) -> LLMResponse: ...


class GeminiClient(LLMClient):
    """Google Gemini (free tier, Flash-Lite or Flash) through the google-genai SDK."""

    def __init__(self, api_key: str, model: str | None = None):
        cfg = get_config()["llm"]
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            raise LLMError("google-genai is not installed") from None
        self._types = types
        self.model = model or os.getenv(cfg["model_env"]) or cfg["default_model"]
        self._client = genai.Client(api_key=api_key,
                                    http_options=types.HttpOptions(timeout=int(cfg["timeout_seconds"]) * 1000))

    def _contents(self, messages: list[dict]):
        t = self._types
        out = []
        merging_tools = False
        for msg in messages:
            role = msg["role"]
            if role == "user":
                out.append(t.Content(role="user", parts=[t.Part.from_text(text=msg["text"])]))
            elif role == "assistant":
                if msg.get("raw") is not None:
                    out.append(msg["raw"])
                else:
                    out.append(t.Content(role="model", parts=[t.Part.from_text(text=msg.get("text") or "")]))
            elif role == "tool":
                part = t.Part.from_function_response(name=msg["name"], response={"result": msg["result"]})
                if out and getattr(out[-1], "role", None) == "user" and merging_tools:
                    out[-1].parts.append(part)     # several tool results share one turn
                else:
                    out.append(t.Content(role="user", parts=[part]))
                merging_tools = True
                continue
            merging_tools = False
        return out

    def generate(self, system, messages, tools, max_tokens, json_mode=False) -> LLMResponse:
        t = self._types
        try:
            config = t.GenerateContentConfig(
                system_instruction=system, max_output_tokens=max_tokens, temperature=0.2,
                tools=[t.Tool(function_declarations=tools)] if tools else None,
                response_mime_type="application/json" if json_mode else None,
                automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True))
            resp = self._client.models.generate_content(
                model=self.model, contents=self._contents(messages), config=config)
        except Exception as exc:     # rate limit, timeout, no network, bad key ...
            raise LLMError(type(exc).__name__) from None
        usage = getattr(resp, "usage_metadata", None)
        tin = int(getattr(usage, "prompt_token_count", 0) or 0)
        tout = int(getattr(usage, "candidates_token_count", 0) or 0)
        log.info("llm_call model=%s tokens_in=%d tokens_out=%d", self.model, tin, tout)
        calls = [ToolCall(fc.name, dict(fc.args or {})) for fc in (getattr(resp, "function_calls", None) or [])]
        raw = resp.candidates[0].content if getattr(resp, "candidates", None) else None
        text = None
        if not calls:
            try:
                text = resp.text
            except Exception:
                text = None
        return LLMResponse(text=text, tool_calls=calls, raw=raw, tokens_in=tin, tokens_out=tout)


def build_llm_from_env() -> LLMClient | None:
    """None when no key is configured: chat then answers from templates only."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    try:
        return GeminiClient(key)
    except LLMError:
        return None
