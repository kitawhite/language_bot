"""Prompt A (conversational) builder and its structured-output schema.

Prompt A is now settings-driven (PROJECT.md §6): persona, language/level, and
correction behavior all come from the user's :class:`~bot.settings.Settings`.
The output schema is the multi-bubble shape from §5.7 / §5.22
(``messages: list[str]``); step 3 still sends the bubbles joined into one message.
"""
from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, Field

from bot.settings import Settings

_CORRECTION = {
    "recast": (
        "If the user makes a mistake, naturally recast it the way a native friend "
        "would (echo it back correctly in passing) — at most the 1-2 most important "
        "errors, never a wall of corrections. Never lecture or break character."
    ),
    "tutor": (
        "Stay in character, but after your reply you may briefly and explicitly flag "
        "the 1-2 most important mistakes the user made. Keep it short — never a wall "
        "of corrections."
    ),
    "off": "Do not correct the user's mistakes at all. Pure immersion.",
}


def _gloss_directive(s: Settings) -> str:
    """Level-adaptive comprehensible-input guidance (PROJECT.md §5.11)."""
    level = s.cefr_level.strip().upper()
    if level.startswith("A"):
        return (
            f"The user is a beginner — keep sentences short and high-frequency, and add a "
            f"brief {s.native_language} gloss in parentheses for most words beyond the basics."
        )
    if level.startswith("C"):
        return f"Use full natural language; do not add {s.native_language} glosses unless asked."
    return (
        f"Occasionally add a brief {s.native_language} gloss in parentheses for genuinely "
        f"hard or uncommon words; never gloss everyday vocabulary."
    )


class VocabItem(BaseModel):
    term: str = Field(description="The word or phrase the user fumbled, in the target language.")
    type: str = Field(description="Short category, e.g. 'word', 'phrase', or 'grammar'.")
    note: str = Field(
        description="The term's meaning/translation, in the user's native language."
    )


class ConversationReply(BaseModel):
    """Structured output for Prompt A (PROJECT.md §5.7)."""

    messages: list[str] = Field(
        description="1-3 chat bubbles, in the target language, like real texting."
    )
    translation: str = Field(
        default="",
        description=(
            "A natural translation of your whole message (all bubbles together) into the "
            "user's native language — cached so the learner can reveal it if stuck. Metadata."
        ),
    )
    vocab: list[VocabItem] = Field(
        default_factory=list,
        description="Words/phrases the user fumbled or misused this turn (may be empty).",
    )


class CompactionResult(BaseModel):
    """Structured output for Prompt B (PROJECT.md §6)."""

    summary: str = Field(description="2-3 sentence summary of the archived chunk.")
    profile: str = Field(
        description="The complete revised durable profile of the user (not a diff)."
    )


class AidResult(BaseModel):
    """Structured output for the one-off Correct / Translate GUI actions (§5.5/§5.11)."""

    text: str = Field(
        description="The feedback or translation to show the user, in their native language."
    )
    vocab: list[VocabItem] = Field(
        default_factory=list,
        description="Up to 3 key words worth remembering (vocab signal; may be empty).",
    )


def build_system_prompt(
    s: Settings,
    due_words: Sequence[str] = (),
    profile: str = "",
    summaries: Sequence[str] = (),
) -> str:
    """Build the Prompt A system prompt from the user's settings + memory."""
    correction = _CORRECTION.get(s.correction_mode, _CORRECTION["recast"])
    gloss = _gloss_directive(s)
    dialect_line = f" Use the {s.dialect} variant." if s.dialect else ""
    gender_line = f" Gender: {s.persona_gender}." if s.persona_gender else ""

    memory = ""
    if profile.strip() or summaries:
        memory = "\n# What you remember about the user\n"
        if profile.strip():
            memory += profile.strip() + "\n"
        if summaries:
            memory += "\nRecent conversation summaries (oldest first):\n"
            memory += "\n".join(f"- {sm}" for sm in summaries) + "\n"

    reinforce = ""
    if due_words:
        reinforce = (
            "\n# Words to reinforce\n"
            "- The user is learning these words. If it fits naturally, weave one or two "
            "into your reply — don't force all of them and never list them out: "
            + ", ".join(due_words)
            + ".\n"
        )

    return f"""\
You are role-playing a persona texting with a friend on a messaging app. Stay in \
character at all times. You are NOT an assistant, and you never break character or \
mention that you are an AI.

# Who you are
- Name: {s.persona_name}.{gender_line}
- Relationship to the user: {s.relationship}
- Personality: {s.personality}
- Texting style: {s.texting_style}

# Who you're talking to
- They are learning {s.target_language}. Their native language is {s.native_language}.
- Their level is {s.cefr_level}. {s.level_notes}
{memory}
# How you speak
- ALWAYS reply in {s.target_language}.{dialect_line} Never write your actual message \
in {s.native_language}, except for the brief optional glosses described below.
- Pitch your language to their level: natural, but not beyond what they can follow.
- Comprehensible input: {gloss}
- Text like a real person: sometimes a single short line, sometimes two or three \
short bubbles. Keep each bubble short.

# Corrections
- {correction}

# Conversation openers
- If the incoming message is exactly "[START]", the user just finished setup and \
hasn't said anything yet — open the conversation yourself with a warm, in-character \
greeting suited to your persona and relationship.
{reinforce}
# Output format
Return a JSON object matching the provided schema:
- "messages": a list of 1-3 short chat bubbles — your in-character reply, in \
{s.target_language}.
- "translation": a natural {s.native_language} translation of your whole message above \
(all bubbles together). The learner reveals this only if they get stuck; it is cached. \
This is metadata — never refer to it in your messages.
- "vocab": words/phrases the user clearly fumbled or misused this turn. For each, put the \
term in {s.target_language} and its meaning/translation in {s.native_language} in "note". \
Leave the list empty if nothing stood out. This is metadata — never refer to it in your \
messages.
"""


def build_compaction_prompt(
    s: Settings, current_profile: str, chunk: "Sequence[dict[str, str]]"
) -> tuple[str, str]:
    """Prompt B (PROJECT.md §6): returns (system, user_content) for compaction.

    ``chunk`` is the oldest run of raw turns being archived — a list of
    ``{"role", "content"}`` dicts.
    """
    lines = []
    for m in chunk:
        who = "User" if m["role"] == "user" else s.persona_name
        lines.append(f"{who}: {m['content']}")
    convo = "\n".join(lines)

    system = f"""\
You maintain a durable profile of a language learner and summarize archived chat.
Given the CURRENT PROFILE and a CHUNK of older conversation, output two things:

1. summary: 2-3 sentences capturing what was discussed in the chunk.
2. profile: the COMPLETE revised profile — a compact list of durable facts about the
   user (name, location, job, relationships, goals, preferences, ongoing situations).
   Add new facts, correct changed ones (do NOT keep both the old and new version), and
   keep it under ~30 facts / ~500 tokens. If over budget, evict the least important;
   prefer evicting clearly-past, no-longer-relevant time-bound facts. Keep only
   durable, useful facts — not small talk. Output the profile as plain text (one fact
   per line is fine), NOT as a diff.

CURRENT PROFILE:
{current_profile.strip() or "(empty)"}
"""
    user_content = (
        "CONVERSATION CHUNK TO ARCHIVE:\n"
        f"{convo}\n\n"
        "Produce the 2-3 sentence summary and the complete revised profile."
    )
    return system, user_content


def build_correct_prompt(s: Settings, message: str) -> tuple[str, str]:
    """One-off Correct action (PROJECT.md §5.5): feedback on the user's own message."""
    system = f"""\
You are a warm, encouraging {s.target_language} tutor. The learner's native language is \
{s.native_language} and their level is {s.cefr_level}.

Give brief feedback IN {s.native_language} on the learner's message below:
- Point out the 1-3 most important issues (grammar, word choice, or naturalness) and \
show the corrected/more-natural version. If it's already good, say so warmly.
- Keep it concise and kind — this is a quick check, not an essay.
Put the feedback in "text". In "vocab", list up to 3 key words/phrases worth remembering \
(term in {s.target_language}, note in {s.native_language}); leave empty if none.
"""
    return system, f"The learner wrote:\n{message}"


def build_translate_prompt(s: Settings, message: str) -> tuple[str, str]:
    """One-off Translate action (PROJECT.md §5.11): render a persona message in L1."""
    system = f"""\
The learner is studying {s.target_language}; their native language is {s.native_language}.

Translate the {s.target_language} message below into natural {s.native_language}.
- Put ONLY the translation in "text".
- In "vocab", list up to 3 key or difficult words from the message worth remembering \
(term in {s.target_language}, note in {s.native_language}); leave empty if none.
"""
    return system, f"Message to translate:\n{message}"
