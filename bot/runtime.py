"""Process-wide state shared between the bot and the GUI.

Set once at startup in ``main.py``. Both surfaces run in the same asyncio process
(PROJECT.md §5.20), so the GUI can reach the provider and Telegram bot here, and
both the chat pipeline and compaction serialize on the same lock (§5.16).
"""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from telegram.ext import Application

    from bot.llm.base import LLMProvider

application: "Optional[Application]" = None
provider: "Optional[LLMProvider]" = None

# Serializes every read -> LLM -> write cycle (chat turns, kickoff, compaction, and
# GUI mutations of profile/history). asyncio.Lock is created unbound and binds to
# the running loop on first use (Python 3.10+).
pipeline_lock = asyncio.Lock()

# Serializes a whole inbound reply (typing -> process_turn -> send_bubbles) so a burst
# that arrives while the persona is still sending its previous reply queues behind it
# instead of interleaving (PROJECT.md §5.17). Sits OUTSIDE pipeline_lock: the flush
# path takes turn_lock, then process_turn/compaction take pipeline_lock inside it — a
# consistent order, so the two never deadlock.
turn_lock = asyncio.Lock()
