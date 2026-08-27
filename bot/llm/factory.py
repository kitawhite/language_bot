"""Provider selection & construction (PROJECT.md §5.24).

The user picks a provider in the GUI; per-provider settings (key / model / base URL)
persist in the DB so switching back and forth remembers each one. This module merges
stored settings with sane defaults and an environment-variable key fallback, and builds
the matching :class:`~bot.llm.base.LLMProvider`.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from bot import config, db
from bot.llm.base import LLMProvider
from bot.llm.claude import ClaudeProvider
from bot.llm.ollama import DEFAULT_BASE_URL, OllamaProvider
from bot.llm.openai import OpenAIProvider

logger = logging.getLogger(__name__)

PROVIDERS = ("claude", "openai", "ollama")
# Shown in the GUI dropdown. OpenAI is temporarily disabled per request — the provider
# code stays intact, so re-enabling is just adding "openai" back to this tuple.
ENABLED_PROVIDERS = ("claude", "ollama")
PROVIDER_LABELS = {
    "claude": "Anthropic (Claude)",
    "openai": "OpenAI",
    "ollama": "Local (Ollama)",
}
# Providers that authenticate with an API key (vs. the keyless local runner).
KEYED_PROVIDERS = ("claude", "openai")
_ENV_KEYS = {"claude": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}

# Selectable Anthropic model IDs (authoritative — from the claude-api skill, cached
# 2026-06-24; excludes invitation-only Mythos 5). Stored as {id: label} so the GUI is a
# dropdown and a non-existent chat-model ID can't be entered. Update when the lineup changes.
CLAUDE_MODELS = {
    "claude-sonnet-5": "Sonnet 5 (balanced — recommended)",
    "claude-opus-5": "Opus 5 (most capable)",
    "claude-fable-5": "Fable 5 (most capable, premium pricing)",
    "claude-haiku-4-5": "Haiku 4.5 (fastest, cheapest)",
    "claude-opus-4-8": "Opus 4.8",
    "claude-opus-4-7": "Opus 4.7",
    "claude-opus-4-6": "Opus 4.6",
    "claude-sonnet-4-6": "Sonnet 4.6",
}


@dataclass
class ProviderConfig:
    provider: str
    api_key: str = ""
    model: str = ""
    compaction_model: str = ""
    base_url: str = ""


# Per-provider defaults; blank fields are filled from these when unset. The Claude
# defaults reuse config.py so there's a single source of truth for them.
DEFAULTS = {
    "claude": ProviderConfig(
        "claude", model=config.CONVERSATION_MODEL, compaction_model=config.COMPACTION_MODEL
    ),
    "openai": ProviderConfig("openai", model="gpt-4o", compaction_model="gpt-4o-mini"),
    "ollama": ProviderConfig("ollama", model="", compaction_model="", base_url=DEFAULT_BASE_URL),
}


def active_provider_name() -> str:
    name = db.get_app_config("active_provider")
    return name if name in PROVIDERS else "claude"


def stored_config(provider: str) -> ProviderConfig:
    """Raw per-provider settings from the DB (blank if never saved) — for the GUI form."""
    row = db.get_provider_config(provider)
    if not row:
        return ProviderConfig(provider)
    return ProviderConfig(
        provider=provider,
        api_key=row["api_key"] or "",
        model=row["model"] or "",
        compaction_model=row["compaction_model"] or "",
        base_url=row["base_url"] or "",
    )


def resolve_config(provider: str) -> ProviderConfig:
    """Effective config: stored value, else default; key falls back to the env var."""
    d = DEFAULTS[provider]
    s = stored_config(provider)
    key = s.api_key or os.getenv(_ENV_KEYS.get(provider, ""), "")
    model = s.model or d.model
    compaction = s.compaction_model or d.compaction_model or model
    return ProviderConfig(
        provider=provider,
        api_key=key,
        model=model,
        compaction_model=compaction,
        base_url=s.base_url or d.base_url,
    )


def build(cfg: ProviderConfig) -> LLMProvider:
    mt = config.MAX_TOKENS
    if cfg.provider == "claude":
        return ClaudeProvider(cfg.model, cfg.compaction_model, mt, api_key=cfg.api_key)
    if cfg.provider == "openai":
        return OpenAIProvider(cfg.model, cfg.compaction_model, mt, api_key=cfg.api_key,
                              base_url=cfg.base_url)
    if cfg.provider == "ollama":
        return OllamaProvider(cfg.model, cfg.compaction_model, mt, base_url=cfg.base_url)
    raise ValueError(f"unknown provider {cfg.provider!r}")


def load_active() -> LLMProvider | None:
    """Build the currently-selected provider, or None if it can't be constructed."""
    try:
        return build(resolve_config(active_provider_name()))
    except Exception:
        logger.exception("could not build the active provider")
        return None
