"""Configuration: secrets (from .env) and tunables.

Persona / learner settings are no longer hardcoded here — from step 3 they live in
the DB (``users.settings_json``) and are edited in the GUI (see ``bot/settings.py``).
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

# --- Secrets (from .env) -----------------------------------------------------
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
# ANTHROPIC_API_KEY is read directly by the Anthropic SDK; we only check presence.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# --- Model (PROJECT.md §3; swappable) ---------------------------------------
CONVERSATION_MODEL = "claude-sonnet-5"
COMPACTION_MODEL = "claude-haiku-4-5"  # cheap, occasional (Prompt B)
MAX_TOKENS = 1500

# --- Storage (SQLite; PROJECT.md §7) ----------------------------------------
DB_PATH = os.getenv("DB_PATH", "data/languagebot.sqlite")
# Tier-1 working buffer: replay the last N messages each call (PROJECT.md §5.14).
BUFFER_SIZE = 20

# --- Vocab SRS (PROJECT.md §5.13) -------------------------------------------
# Days until review for each schedule stage; fumbling a word resets it to stage 0.
SRS_INTERVALS = [1, 3, 7, 16, 35, 70]
# How many due words to weave into each reply for reinforcement.
DUE_VOCAB_INJECTION_COUNT = 3

# --- Tiered memory / compaction (PROJECT.md §5.14/§5.15) --------------------
# When raw messages exceed the threshold, compact the oldest CHUNK into a Tier-2
# summary + an updated Tier-3 profile, then drop those raw turns.
COMPACTION_THRESHOLD = 30
COMPACTION_CHUNK = 10
SUMMARIES_KEPT = 5  # Tier-2: keep only the newest N summaries; older fall off.

# --- Multi-bubble sending (PROJECT.md §5.22) --------------------------------
MAX_BUBBLES_PER_REPLY = 4
BUBBLE_DELAY_PER_CHAR = 0.04  # seconds of "typing" per character, before bubbles 2+
BUBBLE_DELAY_MIN = 0.6
BUBBLE_DELAY_MAX = 2.5

# --- GUI (PROJECT.md §5.20) --------------------------------------------------
GUI_TITLE = "Language Bot"
GUI_PORT = int(os.getenv("GUI_PORT", "8080"))
# Native desktop window (via pywebview). Set GUI_NATIVE=0 to fall back to a browser
# tab (e.g. if pywebview has trouble on your machine).
GUI_NATIVE = os.getenv("GUI_NATIVE", "1").lower() not in ("0", "false", "no")


def validate() -> None:
    """Fail fast only on what's truly required to boot: the Telegram token.

    The AI provider + its key are chosen in the GUI (PROJECT.md §5.24), so a provider
    key is no longer required at startup — ANTHROPIC_API_KEY / OPENAI_API_KEY, if set in
    .env, are used as a fallback for the matching provider.
    """
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError(
            "Missing required environment variable TELEGRAM_BOT_TOKEN. "
            "Copy .env.example to .env and fill it in."
        )
