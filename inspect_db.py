#!/usr/bin/env python3
"""Read-only dump of the local Language Bot database (dev tool).

Shows the stored settings, per-user metadata, table counts, and the full
conversation history. Only runs SELECTs, so it's safe to run while the app is
running (SQLite WAL allows concurrent reads).

Usage:
    python inspect_db.py            # uses DB_PATH or data/languagebot.sqlite
    DB_PATH=other.sqlite python inspect_db.py
"""
from __future__ import annotations

import json
import os
import sqlite3

DB_PATH = os.getenv("DB_PATH", "data/languagebot.sqlite")


def main() -> None:
    if not os.path.exists(DB_PATH):
        print(f"No database yet at {DB_PATH!r} — run the app and finish onboarding first.")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    print(f"# Database: {DB_PATH}\n")

    for u in conn.execute("SELECT * FROM users").fetchall():
        print(f"## User {u['user_id']}")
        print(f"  created_at : {u['created_at']}")
        print(f"  onboarded  : {bool(u['onboarded'])}    paused: {bool(u['paused'])}")
        print(f"  next_ping  : {u['next_ping_at']}")
        print("  settings   :")
        if u["settings_json"]:
            pretty = json.dumps(json.loads(u["settings_json"]), indent=2, ensure_ascii=False)
            print("\n".join("    " + line for line in pretty.splitlines()))
        else:
            print("    (none yet)")
        print(f"  profile    : {u['profile'] or '(empty — Tier-3 memory starts in step 5)'}")
        print()

    for tbl in ("messages", "summaries", "vocab"):
        count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        print(f"{tbl}: {count} rows")
    print()

    rows = conn.execute(
        "SELECT created_at, role, content, translation, translation_lang FROM messages ORDER BY id"
    ).fetchall()
    if rows:
        print("## Conversation history (Tier-1 buffer)")
        for m in rows:
            who = "you" if m["role"] == "user" else "bot"
            print(f"  [{m['created_at']}] ({who:>3}) {m['content']}")
            if m["translation"]:
                print(f"                            ↳ [{m['translation_lang']}] {m['translation']}")

    srows = conn.execute(
        "SELECT content, created_at FROM summaries ORDER BY id"
    ).fetchall()
    if srows:
        print("\n## Summaries (Tier-2)")
        for s in srows:
            print(f"  [{s['created_at']}] {s['content']}")

    vrows = conn.execute(
        "SELECT term, type, note, note_lang, interval_idx, next_review FROM vocab ORDER BY next_review"
    ).fetchall()
    if vrows:
        print("\n## Vocab (SRS)")
        for v in vrows:
            note_lang = f" ({v['note_lang']})" if v["note_lang"] else ""
            print(f"  {v['term']}  [{v['type']}] {v['note']}{note_lang}"
                  f"  · stage {v['interval_idx'] + 1} · next {v['next_review']}")

    conn.close()


if __name__ == "__main__":
    main()
