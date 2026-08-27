"""Claude implementation of the LLM provider (PROJECT.md §5.8).

Uses the Anthropic SDK's structured-output support (``messages.parse`` with a
Pydantic model) so replies are schema-validated. Conversation (Prompt A) and
compaction (Prompt B) use different models per config.

Models occasionally emit malformed JSON (a stray trailing comma) or an empty
object; ``messages.parse`` raises ``ValidationError`` when they do. Because
generations vary, we retry a couple of times (a retry almost always parses); and
for the chat path we degrade to an empty reply rather than crash the whole turn.
"""
from __future__ import annotations

import logging

from anthropic import AsyncAnthropic
from pydantic import ValidationError

from bot.llm.base import LLMProvider
from bot.prompts import AidResult, CompactionResult, ConversationReply

logger = logging.getLogger(__name__)

# How many times to ask for schema-valid output before giving up. Retries only fire
# on a parse failure (rare), so the extra cost is paid only on a bad-JSON turn.
_MAX_PARSE_ATTEMPTS = 2


class ClaudeProvider(LLMProvider):
    def __init__(
        self,
        conversation_model: str,
        compaction_model: str,
        max_tokens: int,
        api_key: str = "",
    ) -> None:
        # An explicit key (from the GUI) wins; api_key=None makes the SDK read
        # ANTHROPIC_API_KEY from the environment (backward-compatible).
        self._client = AsyncAnthropic(api_key=api_key or None)
        self._conversation_model = conversation_model
        self._compaction_model = compaction_model
        self._max_tokens = max_tokens

    async def health_check(self) -> str:
        await self._client.models.list()  # raises on a bad/missing key
        return "Claude reachable — API key looks good."

    async def _parse(self, output_format, model: str, system: str, messages):
        """``messages.parse`` with a retry on malformed/empty structured output.

        Returns the parsed Pydantic model, or ``None`` if every attempt failed — the
        caller decides whether that's fatal (compaction/aid) or a soft-degrade (chat).
        Only parse failures are retried here; transport/API errors propagate.
        """
        for attempt in range(1, _MAX_PARSE_ATTEMPTS + 1):
            try:
                response = await self._client.messages.parse(
                    model=model,
                    max_tokens=self._max_tokens,
                    system=system,
                    messages=messages,
                    output_format=output_format,
                )
            except ValidationError as exc:
                logger.warning(
                    "%s: malformed structured output (attempt %d/%d): %s",
                    output_format.__name__, attempt, _MAX_PARSE_ATTEMPTS, exc,
                )
                continue
            if response.parsed_output is not None:
                return response.parsed_output
            logger.warning(
                "%s: no parseable output (attempt %d/%d)",
                output_format.__name__, attempt, _MAX_PARSE_ATTEMPTS,
            )
        return None

    async def converse(
        self, system: str, messages: list[dict[str, str]]
    ) -> ConversationReply:
        reply = await self._parse(
            ConversationReply, self._conversation_model, system, messages
        )
        if reply is not None:
            return reply
        # Every attempt produced unparseable output — degrade to an empty reply so the
        # turn ends with a soft "didn't catch that" rather than an error bubble. The
        # caller treats empty messages that way, and nothing is persisted for it.
        logger.warning(
            "converse: no schema-valid reply after %d attempts; returning empty",
            _MAX_PARSE_ATTEMPTS,
        )
        return ConversationReply(messages=[], translation="", vocab=[])

    async def compact(
        self, system: str, messages: list[dict[str, str]]
    ) -> CompactionResult:
        result = await self._parse(
            CompactionResult, self._compaction_model, system, messages
        )
        if result is None:
            raise RuntimeError("Model returned no parseable compaction output")
        return result

    async def aid(self, system: str, messages: list[dict[str, str]]) -> AidResult:
        result = await self._parse(
            AidResult, self._conversation_model, system, messages
        )
        if result is None:
            raise RuntimeError("Model returned no parseable aid output")
        return result
