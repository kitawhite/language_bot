"""Vocabulary spaced-repetition scheduling (PROJECT.md §5.13).

Pure arithmetic — no AI. Extraction rides along on the reply (see bot.prompts);
this module owns scheduling (intervals), reinforcement (due-word injection), and
the curation operations the GUI uses. Storage lives in :mod:`bot.db`.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from bot import config, db, util

if TYPE_CHECKING:  # runtime uses duck typing; avoid importing prompts at import time
    from bot.prompts import VocabItem

logger = logging.getLogger(__name__)


def _next_review(interval_idx: int) -> str:
    intervals = config.SRS_INTERVALS
    idx = max(0, min(interval_idx, len(intervals) - 1))
    return util.iso_in_days(intervals[idx])


def record_fumbles(user_id: int, items: "list[VocabItem]", note_lang: str) -> None:
    """Store fumbled words; a re-fumble resets that word's schedule to stage 0.

    ``note_lang`` is the native language the notes/translations are written in, so a
    later default-language change can flag them stale (PROJECT.md §5.23).
    """
    for it in items:
        term = (it.term or "").strip()
        if not term:
            continue
        db.upsert_vocab_fumble(
            user_id, term, (it.type or "").strip(), (it.note or "").strip(),
            note_lang, _next_review(0),
        )


def add_manual(user_id: int, term: str, type_: str, note: str, note_lang: str) -> None:
    """Manually add (or re-arm) a word from the GUI."""
    term = term.strip()
    if term:
        db.upsert_vocab_fumble(
            user_id, term, type_.strip(), note.strip(), note_lang, _next_review(0)
        )


def get_due(user_id: int, limit: int):
    """Due words (rows) to weave into the next reply."""
    return db.get_due_vocab(user_id, limit, util.utcnow_iso())


def mark_injected(rows) -> None:
    """Advance the schedule of the words we just injected into a prompt (§5.13)."""
    last = len(config.SRS_INTERVALS) - 1
    for r in rows:
        new_idx = min(r["interval_idx"] + 1, last)
        db.advance_vocab(r["id"], new_idx, _next_review(new_idx))


# --- GUI curation --------------------------------------------------------------

def list_all(user_id: int):
    return db.list_vocab(user_id)


def reset(vocab_id: int) -> None:
    db.reset_vocab(vocab_id, _next_review(0))


def delete(vocab_id: int) -> None:
    db.delete_vocab(vocab_id)


def set_note(vocab_id: int, note: str, note_lang: str) -> None:
    """Update a word's note/translation and record which language it's now in."""
    db.update_vocab_note(vocab_id, note, note_lang)
