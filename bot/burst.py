"""Inbound burst coalescing (PROJECT.md §5.17).

People text in bursts — several short messages in a row. Rather than answer each one,
we hold inbound text in a per-chat buffer and debounce: each new text resets a short
wait; the buffer flushes when the wait elapses OR it reaches the user's max, whichever
comes first. The flushed texts are joined into a single user turn, so the persona
replies once to the whole burst (the "combine" decision).

Everything runs on the one shared event loop, so the per-chat state needs no lock of
its own. Two guarantees make it race-free:

* The debounce timer is a ``loop.call_later`` handle. Cancelling it merely unschedules
  the callback — a clean, atomic operation — so a superseding text can never abort a
  flush half-way through and drop the batch.
* ``_fire`` (the timer callback) drains the buffer synchronously, then launches the
  reply as a task guarded by ``runtime.turn_lock``. That lock is what makes a later
  burst *queue*: it can't start generating until the current reply has finished
  sending its bubbles (the "queue as the next burst" decision). Texts that arrive
  during a reply simply accumulate into the next burst.

Settings (window seconds, max messages) are read live on every message, so GUI changes
take effect on the next text with no restart.
"""
from __future__ import annotations

import asyncio
import logging

from telegram.constants import ChatAction

from bot import conversation, db, runtime
from bot import settings as settings_mod
from bot.llm.base import LLMProvider

logger = logging.getLogger(__name__)

# Hard bounds mirror the GUI clamps (gui/app.py); defence in depth for stored values.
_MAX_WINDOW_SECONDS = 15.0
_MAX_MESSAGES = 10


class _Burst:
    __slots__ = ("pending", "timer")

    def __init__(self) -> None:
        self.pending: list[str] = []
        self.timer: asyncio.TimerHandle | None = None


_bursts: dict[int, _Burst] = {}


def submit(chat_id: int, text: str, bot, provider: LLMProvider) -> None:
    """Add an inbound text to the chat's burst buffer and (re)arm its flush.

    Returns immediately — the reply is produced later by the timer callback. Must be
    called from the running event loop (it is, from the async Telegram handler).
    """
    s = settings_mod.from_json(db.get_settings_json(chat_id))
    window = max(0.0, min(float(s.burst_window_seconds), _MAX_WINDOW_SECONDS))
    limit = max(1, min(int(s.burst_max_messages), _MAX_MESSAGES))

    st = _bursts.get(chat_id)
    if st is None:
        st = _bursts[chat_id] = _Burst()
    st.pending.append(text)

    # Reset the debounce: cancel the old timer (clean unschedule) and re-arm. Hitting
    # the cap flushes on the next loop tick (delay 0) instead of waiting out the window.
    if st.timer is not None:
        st.timer.cancel()
    delay = 0.0 if len(st.pending) >= limit else window
    loop = asyncio.get_running_loop()
    st.timer = loop.call_later(delay, _fire, chat_id, bot, provider)


def _fire(chat_id: int, bot, provider: LLMProvider) -> None:
    """Timer callback: drain the buffer and launch the reply. Synchronous, so the
    drain is atomic with respect to inbound texts."""
    st = _bursts.get(chat_id)
    if st is None:
        return
    st.timer = None
    batch = st.pending
    st.pending = []
    if not batch:
        return
    joined = "\n".join(batch)
    asyncio.create_task(_reply(chat_id, joined, bot, provider))


async def _reply(chat_id: int, joined: str, bot, provider: LLMProvider) -> None:
    """Generate and send the persona's reply to one coalesced burst, serialized so a
    later burst waits until this one has finished sending (PROJECT.md §5.17/§5.22)."""
    async with runtime.turn_lock:
        try:
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            bubbles = await conversation.process_turn(chat_id, joined, provider)
            if not bubbles:
                await _safe_send(bot, chat_id, "⚠️ I didn't catch that — try again?")
                return
            await conversation.send_bubbles(bot, chat_id, bubbles)
        except Exception:
            logger.exception("burst reply failed for chat %s", chat_id)
            await _safe_send(
                bot, chat_id, "⚠️ Something went wrong on my end — try again in a moment."
            )


async def _safe_send(bot, chat_id: int, text: str) -> None:
    try:
        await bot.send_message(chat_id=chat_id, text=text)
    except Exception:
        logger.exception("failed to send notice to chat %s", chat_id)
