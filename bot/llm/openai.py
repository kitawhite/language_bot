"""OpenAI implementation of the LLM provider (PROJECT.md §5.24).

Uses the OpenAI SDK's structured-output ``parse`` helper (Pydantic response_format),
the direct analog of the Claude provider. The SDK is imported lazily so users who pick
Claude or the local Ollama runner don't need the ``openai`` package installed.
"""
from __future__ import annotations

from bot.llm.base import LLMProvider
from bot.prompts import AidResult, CompactionResult, ConversationReply


class OpenAIProvider(LLMProvider):
    def __init__(
        self,
        conversation_model: str,
        compaction_model: str,
        max_tokens: int,
        api_key: str = "",
        base_url: str = "",
    ) -> None:
        try:
            from openai import AsyncOpenAI
        except ImportError as e:  # pragma: no cover - depends on optional dep
            raise RuntimeError(
                "The 'openai' package is required for the OpenAI provider. "
                "Install it with: pip install openai"
            ) from e
        # api_key=None lets the SDK read OPENAI_API_KEY from the environment.
        self._client = AsyncOpenAI(api_key=api_key or None, base_url=base_url or None)
        self._conversation_model = conversation_model
        self._compaction_model = compaction_model
        self._max_tokens = max_tokens

    async def _parse(self, model: str, system: str, messages: list[dict[str, str]], schema):
        completion = await self._client.beta.chat.completions.parse(
            model=model,
            # Newer OpenAI models require max_completion_tokens (max_tokens is deprecated).
            max_completion_tokens=self._max_tokens,
            messages=[{"role": "system", "content": system}, *messages],
            response_format=schema,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise RuntimeError("OpenAI returned no parseable output")
        return parsed

    async def converse(
        self, system: str, messages: list[dict[str, str]]
    ) -> ConversationReply:
        return await self._parse(self._conversation_model, system, messages, ConversationReply)

    async def compact(
        self, system: str, messages: list[dict[str, str]]
    ) -> CompactionResult:
        return await self._parse(self._compaction_model, system, messages, CompactionResult)

    async def aid(self, system: str, messages: list[dict[str, str]]) -> AidResult:
        return await self._parse(self._conversation_model, system, messages, AidResult)

    async def health_check(self) -> str:
        await self._client.models.list()  # raises on a bad/missing key
        return "OpenAI reachable — API key looks good."
