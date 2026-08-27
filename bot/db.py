"""SQLite storage: schema + queries (PROJECT.md §7).

Built-in ``sqlite3``, one local file, called synchronously — queries are
sub-millisecond and there's a single user (§5.20). A single module-level
connection is opened by :func:`init_db` and reused; all access is serialized by
the app's global lock (§5.16).

Step 2 wires up Tier-1 persistence (``users`` + the ``messages`` working buffer).
The ``summaries`` and ``vocab`` tables are created now but not used until later
steps (5 and 4 respectively).
"""
from __future__ import annotations

import os
import sqlite3

from bot.util import utcnow_iso

_conn: sqlite3.Connection | None = None

# INTEGER PRIMARY KEY (no AUTOINCREMENT) stays Postgres-clean and still yields
# monotonically increasing ids for our append-only insert pattern.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id         INTEGER PRIMARY KEY,           -- Telegram chat id
    created_at      TEXT    NOT NULL,
    onboarded       INTEGER NOT NULL DEFAULT 0,
    onboarding_step TEXT,
    settings_json   TEXT,
    profile         TEXT,
    next_ping_at    TEXT,
    paused          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    id               INTEGER PRIMARY KEY,
    user_id          INTEGER NOT NULL REFERENCES users(user_id),
    role             TEXT    NOT NULL,              -- 'user' | 'assistant'
    content          TEXT    NOT NULL,
    translation      TEXT,                          -- cached L1 translation (assistant msgs)
    translation_lang TEXT,                          -- native language the translation is in
    created_at       TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id, id);

CREATE TABLE IF NOT EXISTS summaries (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(user_id),
    content    TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_summaries_user ON summaries(user_id, id);

CREATE TABLE IF NOT EXISTS vocab (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(user_id),
    term         TEXT    NOT NULL,
    type         TEXT,
    note         TEXT,                              -- the term's L1 meaning/translation
    note_lang    TEXT,                              -- native language the note is in
    interval_idx INTEGER NOT NULL DEFAULT 0,
    next_review  TEXT,
    created_at   TEXT    NOT NULL,
    UNIQUE(user_id, term)
);
CREATE INDEX IF NOT EXISTS idx_vocab_due ON vocab(user_id, next_review);

CREATE TABLE IF NOT EXISTS app_config (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS provider_config (
    provider         TEXT PRIMARY KEY,              -- 'claude' | 'openai' | 'ollama'
    api_key          TEXT,
    model            TEXT,
    compaction_model TEXT,
    base_url         TEXT
);
"""

# Columns added after the original schema shipped; ALTER them in for older DBs.
_MIGRATIONS = {
    "messages": (("translation", "TEXT"), ("translation_lang", "TEXT")),
    "vocab": (("note_lang", "TEXT"),),
}


def _migrate(conn: sqlite3.Connection) -> None:
    """Add any columns missing from an existing database (idempotent)."""
    for table, columns in _MIGRATIONS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def init_db(db_path: str) -> None:
    """Open the shared connection and create the schema (idempotent)."""
    global _conn
    directory = os.path.dirname(db_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA)
    _migrate(conn)
    conn.commit()
    _conn = conn


def close() -> None:
    """Close the shared connection (called on shutdown)."""
    global _conn
    if _conn is not None:
        _conn.close()
        _conn = None


def _db() -> sqlite3.Connection:
    if _conn is None:
        raise RuntimeError("Database not initialized — call init_db() first.")
    return _conn


def ensure_user(user_id: int) -> None:
    """Create the user row if it doesn't exist yet (no-op otherwise)."""
    db = _db()
    db.execute(
        "INSERT OR IGNORE INTO users (user_id, created_at) VALUES (?, ?)",
        (user_id, utcnow_iso()),
    )
    db.commit()


def add_message(
    user_id: int,
    role: str,
    content: str,
    translation: str | None = None,
    translation_lang: str | None = None,
) -> None:
    """Append a message to the Tier-1 working buffer.

    Assistant messages carry a cached native-language ``translation`` (and the
    language it's in) produced inline by the model (PROJECT.md §5.23).
    """
    db = _db()
    db.execute(
        "INSERT INTO messages (user_id, role, content, translation, translation_lang, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, role, content, translation, translation_lang, utcnow_iso()),
    )
    db.commit()


def set_message_translation(message_id: int, translation: str, translation_lang: str) -> None:
    """Overwrite a message's cached translation (used when the default language changed)."""
    db = _db()
    db.execute(
        "UPDATE messages SET translation = ?, translation_lang = ? WHERE id = ?",
        (translation, translation_lang, message_id),
    )
    db.commit()


def get_recent_messages(user_id: int, limit: int) -> list[dict[str, str]]:
    """Return up to ``limit`` most-recent messages in chronological order,
    shaped for the API (``{"role", "content"}``).

    Leading assistant turns are trimmed so the sequence always starts with a
    user turn (the API requires ``messages[0]`` to be a user message).
    """
    db = _db()
    rows = db.execute(
        "SELECT role, content FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    messages = [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


def get_primary_user() -> int | None:
    """The single (or most-recently-seen) user, for the GUI to target. None if no
    one has contacted the bot yet."""
    row = _db().execute(
        "SELECT user_id FROM users ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    return int(row["user_id"]) if row else None


def get_settings_json(user_id: int) -> str | None:
    row = _db().execute(
        "SELECT settings_json FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    return row["settings_json"] if row else None


def set_settings_json(user_id: int, raw: str) -> None:
    db = _db()
    db.execute("UPDATE users SET settings_json = ? WHERE user_id = ?", (raw, user_id))
    db.commit()


def is_onboarded(user_id: int) -> bool:
    row = _db().execute(
        "SELECT onboarded FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    return bool(row["onboarded"]) if row else False


def set_onboarded(user_id: int, value: bool) -> None:
    db = _db()
    db.execute(
        "UPDATE users SET onboarded = ? WHERE user_id = ?",
        (1 if value else 0, user_id),
    )
    db.commit()


# --- App / provider config (app-level, not per user; PROJECT.md §5.24) -------

def get_app_config(key: str) -> str | None:
    row = _db().execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_app_config(key: str, value: str) -> None:
    db = _db()
    db.execute(
        "INSERT INTO app_config (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    db.commit()


def get_provider_config(provider: str):
    """Row (api_key, model, compaction_model, base_url) for a provider, or None."""
    return _db().execute(
        "SELECT api_key, model, compaction_model, base_url FROM provider_config WHERE provider = ?",
        (provider,),
    ).fetchone()


def set_provider_config(
    provider: str, api_key: str, model: str, compaction_model: str, base_url: str
) -> None:
    """Upsert a provider's settings so switching providers remembers each one."""
    db = _db()
    db.execute(
        """
        INSERT INTO provider_config (provider, api_key, model, compaction_model, base_url)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(provider) DO UPDATE SET
            api_key = excluded.api_key,
            model = excluded.model,
            compaction_model = excluded.compaction_model,
            base_url = excluded.base_url
        """,
        (provider, api_key, model, compaction_model, base_url),
    )
    db.commit()


# --- Vocab (Tier: SRS; PROJECT.md §5.13) ------------------------------------

def upsert_vocab_fumble(
    user_id: int, term: str, type_: str, note: str, note_lang: str, next_review: str
) -> None:
    """Insert a fumbled word, or (on a re-fumble) reset its schedule to stage 0."""
    db = _db()
    db.execute(
        """
        INSERT INTO vocab (user_id, term, type, note, note_lang, interval_idx, next_review, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?, ?)
        ON CONFLICT(user_id, term) DO UPDATE SET
            type = excluded.type,
            note = excluded.note,
            note_lang = excluded.note_lang,
            interval_idx = 0,
            next_review = excluded.next_review
        """,
        (user_id, term, type_, note, note_lang, next_review, utcnow_iso()),
    )
    db.commit()


def get_due_vocab(user_id: int, limit: int, now_iso: str):
    """Rows (id, term, interval_idx) whose review is due, soonest first."""
    return _db().execute(
        """
        SELECT id, term, interval_idx FROM vocab
        WHERE user_id = ? AND next_review IS NOT NULL AND next_review <= ?
        ORDER BY next_review ASC LIMIT ?
        """,
        (user_id, now_iso, limit),
    ).fetchall()


def advance_vocab(vocab_id: int, interval_idx: int, next_review: str) -> None:
    db = _db()
    db.execute(
        "UPDATE vocab SET interval_idx = ?, next_review = ? WHERE id = ?",
        (interval_idx, next_review, vocab_id),
    )
    db.commit()


def list_vocab(user_id: int):
    """All vocab rows for the user (for the GUI), soonest review first."""
    return _db().execute(
        """
        SELECT id, term, type, note, note_lang, interval_idx, next_review, created_at
        FROM vocab WHERE user_id = ? ORDER BY next_review ASC
        """,
        (user_id,),
    ).fetchall()


def reset_vocab(vocab_id: int, next_review: str) -> None:
    db = _db()
    db.execute(
        "UPDATE vocab SET interval_idx = 0, next_review = ? WHERE id = ?",
        (next_review, vocab_id),
    )
    db.commit()


def delete_vocab(vocab_id: int) -> None:
    db = _db()
    db.execute("DELETE FROM vocab WHERE id = ?", (vocab_id,))
    db.commit()


def update_vocab_note(vocab_id: int, note: str, note_lang: str) -> None:
    db = _db()
    db.execute(
        "UPDATE vocab SET note = ?, note_lang = ? WHERE id = ?", (note, note_lang, vocab_id)
    )
    db.commit()


# --- Tiered memory: compaction (Tier 1 -> Tier 2/3; PROJECT.md §5.14) --------

def count_messages(user_id: int) -> int:
    return _db().execute(
        "SELECT COUNT(*) FROM messages WHERE user_id = ?", (user_id,)
    ).fetchone()[0]


def get_oldest_messages(user_id: int, limit: int):
    """The oldest `limit` raw turns (id, role, content), for archiving."""
    return _db().execute(
        "SELECT id, role, content FROM messages WHERE user_id = ? ORDER BY id ASC LIMIT ?",
        (user_id, limit),
    ).fetchall()


def delete_messages(ids: list[int]) -> None:
    if not ids:
        return
    db = _db()
    db.executemany("DELETE FROM messages WHERE id = ?", [(i,) for i in ids])
    db.commit()


def list_messages(user_id: int):
    """All raw turns for the user, chronological (for the GUI history view)."""
    return _db().execute(
        "SELECT id, role, content, translation, translation_lang, created_at "
        "FROM messages WHERE user_id = ? ORDER BY id",
        (user_id,),
    ).fetchall()


def clear_messages(user_id: int) -> None:
    db = _db()
    db.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
    db.commit()


# Tier 3: the profile (single text column, read-modify-write).
def get_profile(user_id: int) -> str | None:
    row = _db().execute(
        "SELECT profile FROM users WHERE user_id = ?", (user_id,)
    ).fetchone()
    return row["profile"] if row else None


def set_profile(user_id: int, profile: str) -> None:
    db = _db()
    db.execute("UPDATE users SET profile = ? WHERE user_id = ?", (profile, user_id))
    db.commit()


# Tier 2: session summaries.
def add_summary(user_id: int, content: str) -> None:
    db = _db()
    db.execute(
        "INSERT INTO summaries (user_id, content, created_at) VALUES (?, ?, ?)",
        (user_id, content, utcnow_iso()),
    )
    db.commit()


def get_summaries(user_id: int, limit: int) -> list[str]:
    """The newest `limit` summaries, returned oldest-first (for the prompt)."""
    rows = _db().execute(
        "SELECT content FROM summaries WHERE user_id = ? ORDER BY id DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    return [r["content"] for r in reversed(rows)]


def prune_summaries(user_id: int, keep: int) -> None:
    """Drop all but the newest `keep` summaries for the user."""
    db = _db()
    db.execute(
        """
        DELETE FROM summaries
        WHERE user_id = ? AND id NOT IN (
            SELECT id FROM summaries WHERE user_id = ? ORDER BY id DESC LIMIT ?
        )
        """,
        (user_id, user_id, keep),
    )
    db.commit()


def clear_summaries(user_id: int) -> None:
    db = _db()
    db.execute("DELETE FROM summaries WHERE user_id = ?", (user_id,))
    db.commit()
