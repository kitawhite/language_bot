"""Tiered-memory compaction (Tier 1 -> Tier 2/3; PROJECT.md §5.14/§5.15).

When the raw working buffer grows past a threshold, the oldest chunk is archived:
Prompt B (cheap model) turns it into a 2-3 sentence summary (Tier 2) and a
read-modify-write revision of the durable profile (Tier 3), then the raw turns are
dropped and old summaries pruned. Runs as a background task after a reply is sent,
serialized on the shared pipeline lock.
"""
from __future__ import annotations

import logging

from bot import config, db, runtime
from bot import settings as settings_mod
from bot.llm.base import LLMProvider
from bot.prompts import build_compaction_prompt

logger = logging.getLogger(__name__)


async def maybe_compact(user_id: int, provider: LLMProvider) -> None:
    """Compact the oldest chunk if the buffer has overflowed. Never raises."""
    try:
        async with runtime.pipeline_lock:
            if db.count_messages(user_id) <= config.COMPACTION_THRESHOLD:
                return

            chunk = db.get_oldest_messages(user_id, config.COMPACTION_CHUNK)
            if not chunk:
                return

            settings = settings_mod.from_json(db.get_settings_json(user_id))
            current_profile = db.get_profile(user_id) or ""
            system, user_content = build_compaction_prompt(settings, current_profile, chunk)

            result = await provider.compact(
                system, [{"role": "user", "content": user_content}]
            )

            db.add_summary(user_id, result.summary)
            db.set_profile(user_id, result.profile)
            db.delete_messages([m["id"] for m in chunk])
            db.prune_summaries(user_id, config.SUMMARIES_KEPT)

            logger.info(
                "compacted %d msgs for user %s; profile now ~%d chars",
                len(chunk), user_id, len(result.profile),
            )
    except Exception:
        logger.exception("compaction failed for user %s", user_id)
