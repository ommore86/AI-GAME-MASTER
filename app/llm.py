"""OpenAI-compatible chat completions client with timeout and Qwen3 thinking-tag stripping."""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.config import Settings


class LLMUnavailableError(RuntimeError):
    """Raised when the local LLM endpoint is unreachable, errors, or times out."""


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_OPEN_THINK_RE = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)


def strip_thinking(text: str) -> str:
    """Remove Qwen3 <think>...</think> reasoning blocks from model output."""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    cleaned = _OPEN_THINK_RE.sub("", cleaned)
    return cleaned.strip()


class OpenAICompatClient:
    """Thin async client for an OpenAI-compatible /v1/chat/completions endpoint."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 350,
    ) -> str:
        url = f"{self.settings.llm_base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key and self.settings.llm_api_key.lower() != "none":
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"

        payload: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.settings.llm_timeout_seconds
            ) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPError) as exc:
            raise LLMUnavailableError(f"Model request failed: {exc}") from exc

        if resp.status_code >= 400:
            raise LLMUnavailableError(
                f"Model server returned HTTP {resp.status_code}: {resp.text[:200]}"
            )

        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailableError(f"Malformed response from model server: {exc}") from exc

        if not isinstance(content, str):
            raise LLMUnavailableError("Model server returned non-string content")
        return content

