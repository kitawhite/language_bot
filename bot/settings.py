"""User settings: model, defaults, and (de)serialization (PROJECT.md §8).

Stored as JSON in ``users.settings_json``. Step 3 covers the persona + language/
learning essentials; more §8 fields can be added later without a migration —
:func:`from_json` ignores unknown keys and fills missing ones with defaults.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields

CORRECTION_MODES = ("recast", "tutor", "off")
CEFR_LEVELS = ("A1", "A2", "B1", "B1-B2", "B2", "C1", "C2")
RELATIONSHIPS = ("friend", "partner", "teacher", "coworker", "language partner")


@dataclass
class Settings:
    # Language / learning
    target_language: str = "Japanese"
    native_language: str = "English"
    dialect: str = ""
    cefr_level: str = "B1-B2"
    level_notes: str = (
        "About 4 years of study; comfortable in everyday and practical situations. "
        "Literary, legal, and contract language are out of range — avoid that register."
    )
    correction_mode: str = "recast"  # one of CORRECTION_MODES
    # Persona
    persona_name: str = "ハルカ"
    persona_gender: str = ""
    relationship: str = "friend"  # one of RELATIONSHIPS
    personality: str = "warm, curious, upbeat, a little playful; asks follow-up questions"
    texting_style: str = "casual spoken style, short messages, the occasional emoji"
    # Inbound burst coalescing (PROJECT.md §5.17): hold rapid-fire texts and answer them
    # as one turn. Window is the debounce in seconds (reset by each new text); max is the
    # message count that triggers an immediate flush. burst_max_messages=1 => no buffering.
    burst_window_seconds: float = 3.0
    burst_max_messages: int = 5


def from_json(raw: str | None) -> Settings:
    """Parse settings JSON, tolerating missing/unknown keys."""
    if not raw:
        return Settings()
    data = json.loads(raw)
    known = {f.name for f in fields(Settings)}
    return Settings(**{k: v for k, v in data.items() if k in known})


def to_json(settings: Settings) -> str:
    return json.dumps(asdict(settings), ensure_ascii=False)
