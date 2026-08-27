"""Core conversation pipeline (PROJECT.md §4).

Shared by the Telegram handler (reactive turns) and the onboarding kickoff
(a synthetic ``[START]`` turn). The read -> LLM -> write cycle is serialized by the
shared pipeline lock (§5.16). Prompt A carries the durable profile + recent
summaries (§5.14); vocab reinforcement (§5.13) rides along; and after a successful
turn a background compaction is scheduled (§5.15).
"""
from __future__ import annotations

import asyncio
import logging

from telegram.constants import ChatAction

from bot import config, db, memory, runtime, vocab
from bot import settings as settings_mod
from bot.llm.base import LLMProvider
from bot.prompts import build_system_prompt

logger = logging.getLogger(__name__)

START_MARKER = "[START]"


def _typing_delay(text: str) -> float:
    secs = len(text) * config.BUBBLE_DELAY_PER_CHAR
    return max(config.BUBBLE_DELAY_MIN, min(secs, config.BUBBLE_DELAY_MAX))


async def send_bubbles(bot, chat_id: int, bubbles: list[str]) -> None:
    """Send reply bubbles as separate Telegram messages, with a typing indicator and a
    length-proportional pause before each follow-up bubble (PROJECT.md §5.22)."""
    for i, bubble in enumerate(bubbles[: config.MAX_BUBBLES_PER_REPLY]):
        if i > 0:
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            await asyncio.sleep(_typing_delay(bubble))
        await bot.send_message(chat_id=chat_id, text=bubble)


async def process_turn(user_id: int, incoming_text: str, provider: LLMProvider) -> list[str]:
    """Run one turn through the pipeline; persist the completed exchange.

    Returns the reply bubbles (empty list if the model produced nothing). The
    provider's exceptions propagate to the caller; on failure nothing is written.
    """
    async with runtime.pipeline_lock:
        db.ensure_user(user_id)
        settings = settings_mod.from_json(db.get_settings_json(user_id))

        due_rows = vocab.get_due(user_id, config.DUE_VOCAB_INJECTION_COUNT)
        profile = db.get_profile(user_id) or ""
        summaries = db.get_summaries(user_id, config.SUMMARIES_KEPT)
        system = build_system_prompt(
            settings,
            due_words=[r["term"] for r in due_rows],
            profile=profile,
            summaries=summaries,
        )

        buffer = db.get_recent_messages(user_id, config.BUFFER_SIZE)
        api_messages = buffer + [{"role": "user", "content": incoming_text}]

        reply = await provider.converse(system, api_messages)

        bubbles = [b for b in (reply.messages or []) if b and b.strip()]
        if not bubbles:
            return []

        text = "\n".join(bubbles)
        native = settings.native_language
        db.add_message(user_id, "user", incoming_text)
        db.add_message(
            user_id,
            "assistant",
            text,
            translation=(reply.translation or "").strip() or None,
            translation_lang=native,
        )

        vocab.mark_injected(due_rows)
        vocab.record_fumbles(user_id, reply.vocab, native)
        if reply.vocab:
            logger.info("stored %d vocab item(s) for user %s", len(reply.vocab), user_id)

    # Lock released — compact in the background so it never delays the reply (§5.15).
    asyncio.create_task(memory.maybe_compact(user_id, provider))
    return bubbles


async def fire_kickoff(user_id: int, provider: LLMProvider, bot) -> None:
    """Fire the post-onboarding greeting: feed a synthetic ``[START]`` through the
    pipeline and send the persona's opening message to the user (PROJECT.md §5.12).
    """
    bubbles = await process_turn(user_id, START_MARKER, provider)
    if bubbles:
        await send_bubbles(bot, user_id, bubbles)
