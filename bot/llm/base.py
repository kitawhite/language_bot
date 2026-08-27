"""LLM provider interface (PROJECT.md §5.8 / §5.24).

The pipeline asks a provider for structured replies — it never calls a vendor SDK
directly. Three providers ship: Claude, OpenAI, and a local Ollama runner; the user
picks one in the GUI (§5.24). New providers implement this same interface.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from bot.prompts import AidResult, CompactionResult, ConversationReply


class LLMProvider(ABC):
    @abstractmethod
    async def converse(
        self, system: str, messages: list[dict[str, str]]
    ) -> ConversationReply:
        """Prompt A: the structured conversational reply for a turn."""
        raise NotImplementedError

    @abstractmethod
    async def compact(
        self, system: str, messages: list[dict[str, str]]
    ) -> CompactionResult:
        """Prompt B: summarize an archived chunk and return the revised profile."""
        raise NotImplementedError

    @abstractmethod
    async def aid(self, system: str, messages: list[dict[str, str]]) -> AidResult:
        """One-off Correct / Translate action: feedback or translation + key vocab."""
        raise NotImplementedError

    async def health_check(self) -> str:
        """Cheap reachability/credentials check for the GUI's "Test connection".

        Return a short success message, or raise with a human-readable reason. Concrete
        providers override this; the default keeps test doubles simple.
        """
        raise NotImplementedError("health_check not implemented for this provider")
