"""Local-model provider via Ollama (PROJECT.md §5.24).

Talks to a local Ollama server (default http://localhost:11434) over its native
``/api/chat`` endpoint, passing our Pydantic schema as the ``format`` constraint so a
smaller local model is forced to emit schema-shaped JSON. Because local models are the
least reliable at this, every call has a **graceful fallback**: if the JSON still can't
be validated, conversation/aid degrade to a single plain bubble rather than erroring
(compaction, which runs in the background, simply raises and is skipped upstream).

No API key and nothing leaves the machine. The user installs Ollama separately and
``ollama pull``s a model.
"""
from __future__ import annotations

import json
import logging

import httpx

from bot.llm.base import LLMProvider
from bot.prompts import AidResult, CompactionResult, ConversationReply

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://localhost:11434"


class OllamaProvider(LLMProvider):
    def __init__(
        self,
        conversation_model: str,
        compaction_model: str,
        max_tokens: int,
        base_url: str = "",
    ) -> None:
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._conversation_model = conversation_model
        self._compaction_model = compaction_model
        self._max_tokens = max_tokens

    async def _chat(self, model: str, system: str, messages: list[dict[str, str]], schema) -> str:
        """POST to /api/chat with a schema constraint; return the raw content string."""
        payload = {
            "model": model,
            "stream": False,
            "messages": [{"role": "system", "content": system}, *messages],
            "format": schema.model_json_schema(),
            "options": {"num_predict": self._max_tokens},
        }
        # Local generation can be slow on first load; give it room.
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0)) as client:
            resp = await client.post(f"{self._base_url}/api/chat", json=payload)
            resp.raise_for_status()
            return resp.json()["message"]["content"]

    async def converse(
        self, system: str, messages: list[dict[str, str]]
    ) -> ConversationReply:
        content = await self._chat(self._conversation_model, system, messages, ConversationReply)
        try:
            return ConversationReply.model_validate_json(content)
        except Exception:
            logger.warning("Ollama converse: invalid structured output, using fallback")
            text = content.strip()
            return ConversationReply(messages=[text] if text else ["…"], translation="", vocab=[])

    async def compact(
        self, system: str, messages: list[dict[str, str]]
    ) -> CompactionResult:
        content = await self._chat(self._compaction_model, system, messages, CompactionResult)
        # No safe fallback for a profile rewrite — let the caller (maybe_compact) skip.
        return CompactionResult.model_validate_json(content)

    async def aid(self, system: str, messages: list[dict[str, str]]) -> AidResult:
        content = await self._chat(self._conversation_model, system, messages, AidResult)
        try:
            return AidResult.model_validate_json(content)
        except Exception:
            logger.warning("Ollama aid: invalid structured output, using fallback")
            return AidResult(text=content.strip(), vocab=[])

    async def health_check(self) -> str:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as client:
            resp = await client.get(f"{self._base_url}/api/tags")
            resp.raise_for_status()
            tags = [m.get("name", "") for m in resp.json().get("models", [])]
        if self._model_missing(tags):
            raise RuntimeError(
                f"Ollama is running but model '{self._conversation_model}' isn't pulled. "
                f"Run:  ollama pull {self._conversation_model}"
            )
        return f"Ollama reachable at {self._base_url} — {len(tags)} model(s) installed."

    def _model_missing(self, tags: list[str]) -> bool:
        m = self._conversation_model
        if not m:
            return False
        # Ollama resolves a bare name (e.g. "qwen2.5") to a tagged one ("qwen2.5:latest").
        return not any(t == m or t.startswith(m + ":") for t in tags)


def list_installed_models(base_url: str, timeout: float = 3.0) -> list[str]:
    """Fetch pulled model names for the GUI dropdown; returns [] if unreachable."""
    url = (base_url or DEFAULT_BASE_URL).rstrip("/")
    try:
        resp = httpx.get(f"{url}/api/tags", timeout=timeout)
        resp.raise_for_status()
        return [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
    except Exception:
        return []
