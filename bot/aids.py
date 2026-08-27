"""One-off learning aids triggered from the GUI (PROJECT.md §5.5 / §5.11 / §5.23).

Correct = feedback on the learner's own message; it feeds the vocab signal (§5.13).
Translate = render a persona message (or a vocab term) in the learner's language; it
does NOT record vocab, because translations are cached and re-runs would just churn the
schedule — it's only called on a cache miss (a default-language change). Both are
single-shot calls whose result shows in the GUI (never in Telegram), and neither touches
the conversation buffer or profile, so they run without the pipeline lock.
"""
from __future__ import annotations

import logging

from bot import db, vocab
from bot import settings as settings_mod
from bot.llm.base import LLMProvider
from bot.prompts import build_correct_prompt, build_translate_prompt

logger = logging.getLogger(__name__)


async def correct(provider: LLMProvider, user_id: int, message: str) -> str:
    settings = settings_mod.from_json(db.get_settings_json(user_id))
    system, user_content = build_correct_prompt(settings, message)
    result = await provider.aid(system, [{"role": "user", "content": user_content}])
    if result.vocab:
        vocab.record_fumbles(user_id, result.vocab, settings.native_language)
    return result.text


async def translate(provider: LLMProvider, user_id: int, message: str) -> str:
    settings = settings_mod.from_json(db.get_settings_json(user_id))
    system, user_content = build_translate_prompt(settings, message)
    result = await provider.aid(system, [{"role": "user", "content": user_content}])
    return result.text
