"""Telegram handlers: chat-only (PROJECT.md §5.19).

Un-onboarded contacts are recorded silently — the GUI detects the link and drives
onboarding; Telegram sends no chrome. Onboarded users' plain text is coalesced by a
short per-chat burst buffer (§5.17) before going through the shared conversation
pipeline. There are no commands.
"""
from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

from bot import burst, db, runtime

logger = logging.getLogger(__name__)


async def handle_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    chat = update.effective_chat
    if message is None or chat is None:
        return
    chat_id = chat.id

    # First contact (incl. tapping Start) links the account; the GUI onboards it.
    db.ensure_user(chat_id)
    if not db.is_onboarded(chat_id):
        logger.info("Un-onboarded contact from chat %s (GUI will onboard)", chat_id)
        return  # stay silent — Telegram is chat-only; the GUI gives feedback

    text = (message.text or "").strip()
    if not text or text.startswith("/"):
        return  # no commands; ignore non-text

    if runtime.provider is None:
        await message.reply_text(
            "⚠️ No AI provider is set up yet — open the app and choose one in Settings."
        )
        return

    # Hold the text in a short per-chat burst buffer and return; once the buffer settles
    # (or fills), its flush task produces the reply (PROJECT.md §5.17). Stays silent in
    # the meantime — no typing indicator until the burst actually flushes.
    burst.submit(chat_id, text, context.bot, runtime.provider)
