"""NiceGUI control panel: onboarding + settings + vocab (PROJECT.md §5.19 / §5.21).

Runs in the same process as the Telegram bot. Before onboarding it shows the
link/setup flow; after, a tabbed panel (Settings, Vocab). Conversation / profile
views come in later steps. Importing this module registers the page route.
"""
from __future__ import annotations

import logging

from nicegui import ui

from bot import aids, config, conversation, db, runtime, util, vocab
from bot import settings as settings_mod
from bot.llm import factory
from bot.llm.ollama import list_installed_models
from bot.settings import CEFR_LEVELS, CORRECTION_MODES, RELATIONSHIPS, Settings

logger = logging.getLogger(__name__)


@ui.page("/")
def index() -> None:
    with ui.column().classes("w-full max-w-2xl mx-auto p-6 gap-3"):
        ui.label("Language Bot").classes("text-2xl font-bold")
        _content()


# Which tab is active, remembered across _content.refresh() so a vocab/memory/history
# mutation (which refreshes the whole panel) doesn't snap the user back to Settings.
# Single user, so one module-level value is enough (mirrors the single-lock choice).
_active_tab = "Settings"


def _remember_tab(name: object) -> None:
    # NiceGUI >=3.6 delivers the tab *name* (a str) as the on_change value; ignore
    # anything else so a stray/None value can't wipe the remembered tab.
    global _active_tab
    if isinstance(name, str) and name:
        _active_tab = name


@ui.refreshable
def _content() -> None:
    user_id = db.get_primary_user()
    if user_id is None:
        _render_link_step()
    elif not db.is_onboarded(user_id):
        _render_settings_form(user_id, onboarded=False)
    else:
        with ui.tabs(value=_active_tab, on_change=lambda e: _remember_tab(e.value)) as tabs:
            tab_settings = ui.tab("Settings")
            tab_vocab = ui.tab("Vocab")
            tab_memory = ui.tab("Memory")
            tab_history = ui.tab("History")
        with ui.tab_panels(tabs, value=_active_tab).classes("w-full"):
            with ui.tab_panel(tab_settings):
                _render_provider_section(user_id)
                ui.separator().classes("my-4")
                _render_settings_form(user_id, onboarded=True)
            with ui.tab_panel(tab_vocab):
                _render_vocab_view(user_id)
            with ui.tab_panel(tab_memory):
                _render_memory_view(user_id)
            with ui.tab_panel(tab_history):
                _render_history_view(user_id)


def _render_link_step() -> None:
    ui.label("Step 1 — link Telegram").classes("text-lg font-semibold")
    ui.markdown(
        "Open Telegram, find your bot, and tap **Start** (or send it any message).\n\n"
        "That links your account so the persona can text you. This page updates "
        "automatically once you're linked."
    )
    with ui.row().classes("items-center gap-2"):
        ui.spinner(size="lg")
        ui.label("Waiting for your first message…").classes("text-gray-500")

    def _poll() -> None:
        if db.get_primary_user() is not None:
            _content.refresh()

    ui.timer(1.5, _poll)


def _render_provider_section(user_id: int) -> None:
    """Choose the AI provider and its credentials/endpoint (PROJECT.md §5.24)."""
    ui.label("AI provider").classes("text-lg font-semibold")
    ui.label(
        "Which model answers you. Anthropic and OpenAI need an API key (stored locally in "
        "your database). Local (Ollama) runs on your machine — no key, no cost."
    ).classes("text-xs text-gray-500")

    enabled = factory.ENABLED_PROVIDERS
    active = factory.active_provider_name()
    provider_sel = ui.select(
        {p: factory.PROVIDER_LABELS[p] for p in enabled},
        value=active if active in enabled else enabled[0], label="Provider",
    ).classes("w-full")

    fields: dict[str, object] = {}
    box = ui.column().classes("w-full gap-2")

    def _build_fields() -> None:
        box.clear()
        fields.clear()
        p = provider_sel.value
        cfg = factory.stored_config(p)
        d = factory.DEFAULTS[p]
        with box:
            if p == "claude":
                fields["api_key"] = ui.input(
                    "API key", value=cfg.api_key, password=True, password_toggle_button=True,
                    placeholder="stored locally in your DB (blank = use .env)",
                ).classes("w-full")
                # Dropdowns of real model IDs — can't pick a model that doesn't exist.
                fields["model"] = ui.select(
                    dict(factory.CLAUDE_MODELS), label="Model",
                    value=cfg.model if cfg.model in factory.CLAUDE_MODELS else d.model,
                ).classes("w-full")
                fields["compaction_model"] = ui.select(
                    {"": f"(default — {d.compaction_model})", **factory.CLAUDE_MODELS},
                    label="Compaction model",
                    value=cfg.compaction_model if cfg.compaction_model in factory.CLAUDE_MODELS else "",
                ).classes("w-full")
            elif p == "openai":  # kept for when OpenAI is re-enabled in ENABLED_PROVIDERS
                fields["api_key"] = ui.input(
                    "API key", value=cfg.api_key, password=True, password_toggle_button=True,
                    placeholder="stored locally in your DB (blank = use .env)",
                ).classes("w-full")
                fields["model"] = ui.input("Model", value=cfg.model or d.model).classes("w-full")
                fields["compaction_model"] = ui.input(
                    "Compaction model (optional)", value=cfg.compaction_model,
                    placeholder=f"default: {d.compaction_model}",
                ).classes("w-full")
            else:  # ollama
                base = cfg.base_url or d.base_url
                fields["base_url"] = ui.input("Ollama URL", value=base).classes("w-full")
                installed = list_installed_models(base, timeout=1.5)
                if installed:
                    value = cfg.model if cfg.model in installed else installed[0]
                    fields["model"] = ui.select(
                        installed, value=value, label="Model (installed)", with_input=True,
                    ).classes("w-full")
                else:
                    fields["model"] = ui.input(
                        "Model", value=cfg.model,
                        placeholder="e.g. qwen2.5 — start Ollama and pull a model first",
                    ).classes("w-full")
                    ui.label(
                        "No local models found. Install Ollama, run it, then "
                        "`ollama pull qwen2.5`."
                    ).classes("text-xs text-orange-600")
                fields["compaction_model"] = ui.input(
                    "Compaction model (optional)", value=cfg.compaction_model,
                    placeholder="default: same as model",
                ).classes("w-full")

    provider_sel.on_value_change(lambda *_: _build_fields())
    _build_fields()

    def _form_config() -> "factory.ProviderConfig":
        def val(key: str) -> str:
            w = fields.get(key)
            return (w.value or "").strip() if w is not None else ""
        return factory.ProviderConfig(
            provider=provider_sel.value, api_key=val("api_key"), model=val("model"),
            compaction_model=val("compaction_model"), base_url=val("base_url"),
        )

    async def _save() -> None:
        cfg = _form_config()
        db.set_provider_config(
            cfg.provider, cfg.api_key, cfg.model, cfg.compaction_model, cfg.base_url
        )
        db.set_app_config("active_provider", cfg.provider)
        try:
            runtime.provider = factory.build(factory.resolve_config(cfg.provider))
            ui.notify(f"Saved — {factory.PROVIDER_LABELS[cfg.provider]} is now active.",
                      type="positive")
        except Exception as e:
            logger.exception("provider activation failed")
            ui.notify(f"Saved, but couldn't activate: {e}", type="warning")

    async def _test() -> None:
        cfg = _form_config()
        resolved = factory.resolve_config(cfg.provider)  # defaults + env fallback
        eff = factory.ProviderConfig(
            provider=cfg.provider,
            api_key=cfg.api_key or resolved.api_key,
            model=cfg.model or resolved.model,
            compaction_model=cfg.compaction_model or resolved.compaction_model,
            base_url=cfg.base_url or resolved.base_url,
        )
        ui.notify("Testing…")
        try:
            msg = await factory.build(eff).health_check()
            ui.notify(msg, type="positive")
        except Exception as e:
            ui.notify(f"Failed: {e}", type="negative")

    with ui.row().classes("gap-2 mt-2"):
        ui.button("Save provider", on_click=_save)
        ui.button("Test connection", on_click=_test).props("outline")


def _clamp_float(v: object, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(lo, min(x, hi))


def _clamp_int(v: object, lo: int, hi: int, default: int) -> int:
    try:
        x = int(round(float(v)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(lo, min(x, hi))


def _render_settings_form(user_id: int, onboarded: bool) -> None:
    current = settings_mod.from_json(db.get_settings_json(user_id))
    ui.label("Set up your persona" if not onboarded else "Settings").classes(
        "text-lg font-semibold"
    )
    if not onboarded:
        ui.label("✅ Telegram linked. Fill this in and finish setup — your persona "
                 "will send the first message.").classes("text-positive")

    fields: dict[str, object] = {}

    ui.label("Language & learning").classes("font-medium mt-2")
    fields["target_language"] = ui.input("Target language", value=current.target_language)
    fields["native_language"] = ui.input("Native language", value=current.native_language)
    fields["dialect"] = ui.input("Dialect / variant (optional)", value=current.dialect)
    fields["cefr_level"] = ui.select(
        list(CEFR_LEVELS), label="CEFR level", value=current.cefr_level
    )
    fields["correction_mode"] = ui.select(
        list(CORRECTION_MODES), label="Correction mode", value=current.correction_mode
    )
    fields["level_notes"] = ui.textarea("Level notes (optional)", value=current.level_notes)

    ui.label("Persona").classes("font-medium mt-3")
    fields["persona_name"] = ui.input("Name", value=current.persona_name)
    fields["persona_gender"] = ui.input("Gender (optional)", value=current.persona_gender)
    fields["relationship"] = ui.select(
        list(RELATIONSHIPS), label="Relationship", value=current.relationship
    )
    fields["personality"] = ui.textarea("Personality", value=current.personality)
    fields["texting_style"] = ui.textarea("Texting style", value=current.texting_style)

    for widget in fields.values():
        widget.classes("w-full")

    ui.label("Messaging").classes("font-medium mt-3")
    burst_window_w = ui.number(
        "Burst wait (seconds)", value=current.burst_window_seconds,
        min=0, max=15, step=0.5, format="%.1f",
    ).classes("w-full")
    burst_max_w = ui.number(
        "Max messages per burst", value=current.burst_max_messages,
        min=1, max=10, step=1, format="%d",
    ).classes("w-full")
    ui.label(
        "Rapid-fire texts are answered together. The wait resets with each new text and "
        "flushes at the max, whichever comes first. Set max to 1 for no buffering."
    ).classes("text-xs text-grey")

    async def _save() -> None:
        new = Settings(
            **{key: (w.value or "") for key, w in fields.items()},
            burst_window_seconds=_clamp_float(burst_window_w.value, 0.0, 15.0, 3.0),
            burst_max_messages=_clamp_int(burst_max_w.value, 1, 10, 5),
        )
        db.set_settings_json(user_id, settings_mod.to_json(new))
        if not onboarded:
            db.set_onboarded(user_id, True)
            try:
                await conversation.fire_kickoff(
                    user_id, runtime.provider, runtime.application.bot
                )
                ui.notify("Saved! Your persona just texted you on Telegram 🎉", type="positive")
            except Exception:
                logger.exception("kickoff failed")
                ui.notify("Saved, but the first message failed to send — check the logs.",
                          type="warning")
            _content.refresh()
        else:
            ui.notify("Saved.", type="positive")

    ui.button("Finish setup" if not onboarded else "Save", on_click=_save).classes("mt-4")


def _render_vocab_view(user_id: int) -> None:
    items = vocab.list_all(user_id)
    now = util.utcnow_iso()
    stages = len(config.SRS_INTERVALS)
    native = settings_mod.from_json(db.get_settings_json(user_id)).native_language

    ui.label(f"Vocabulary — {len(items)} words").classes("text-lg font-semibold")
    ui.label("Words the persona noticed you fumble land here automatically and resurface "
             "in chat as they come due. The note is the meaning in your default "
             f"language ({native}).").classes("text-xs text-gray-500")

    # Manual add
    with ui.row().classes("items-end gap-2 w-full"):
        term_in = ui.input("Add a word/phrase").classes("grow")
        note_in = ui.input("Note (optional)").classes("grow")

        def _add() -> None:
            if term_in.value and term_in.value.strip():
                vocab.add_manual(user_id, term_in.value, "word", note_in.value or "", native)
                _content.refresh()

        ui.button("Add", on_click=_add)

    if not items:
        ui.label("No vocab yet.").classes("text-gray-500 mt-2")
        return

    for r in items:
        vid = r["id"]
        is_due = r["next_review"] is not None and r["next_review"] <= now
        # A note written in a different language than the current default is stale.
        stale = bool((r["note"] or "").strip()) and r["note_lang"] not in (None, native)

        def _reset(_=None, vid=vid) -> None:
            vocab.reset(vid)
            _content.refresh()

        def _delete(_=None, vid=vid) -> None:
            vocab.delete(vid)
            _content.refresh()

        def _note(e, vid=vid) -> None:
            vocab.set_note(vid, e.value or "", native)

        with ui.card().classes("w-full"):
            with ui.row().classes("items-center justify-between w-full gap-2"):
                with ui.column().classes("gap-0"):
                    with ui.row().classes("items-center gap-2"):
                        ui.label(r["term"]).classes("text-base font-medium")
                        if is_due:
                            ui.badge("due", color="red")
                        if stale:
                            ui.badge(f"note in {r['note_lang']}", color="orange")
                    ui.label(
                        f"stage {r['interval_idx'] + 1}/{stages} · next review "
                        f"{(r['next_review'] or '—')[:10]}"
                    ).classes("text-xs text-gray-500")
                ui.input(value=r["note"] or "", placeholder="note", on_change=_note).classes("grow")
                with ui.row().classes("gap-1"):
                    if stale:
                        ui.button(
                            "Retranslate",
                            on_click=_make_retranslate(user_id, vid, r["term"], native),
                        ).props("flat dense color=orange")
                    ui.button("Reset", on_click=_reset).props("flat dense")
                    ui.button("Delete", on_click=_delete).props("flat dense color=red")


def _render_memory_view(user_id: int) -> None:
    ui.label("Profile (Tier 3)").classes("text-lg font-semibold")
    ui.label("Durable facts the persona remembers — auto-maintained on compaction. "
             "Edit freely; this is the source of truth.").classes("text-xs text-gray-500")
    profile_area = ui.textarea(value=db.get_profile(user_id) or "").classes("w-full").props("rows=10")

    async def _save_profile() -> None:
        async with runtime.pipeline_lock:
            db.set_profile(user_id, profile_area.value or "")
        ui.notify("Profile saved.", type="positive")

    ui.button("Save profile", on_click=_save_profile).classes("mt-1")

    ui.separator().classes("my-4")

    summaries = db.get_summaries(user_id, config.SUMMARIES_KEPT)
    ui.label(f"Session summaries (Tier 2) — {len(summaries)} kept").classes("text-lg font-semibold")
    if not summaries:
        ui.label("No summaries yet — they appear once older messages are compacted.").classes(
            "text-gray-500"
        )
    else:
        for sm in reversed(summaries):  # newest first
            with ui.card().classes("w-full"):
                ui.label(sm).classes("text-sm whitespace-pre-wrap")


def _render_history_view(user_id: int) -> None:
    msgs = db.list_messages(user_id)
    native = settings_mod.from_json(db.get_settings_json(user_id)).native_language
    ui.label(f"Conversation history — {len(msgs)} messages (read-only)").classes(
        "text-lg font-semibold"
    )

    async def _reset() -> None:
        with ui.dialog() as dialog, ui.card():
            ui.label("Reset the conversation? This clears the message buffer and "
                     "summaries. Your profile, vocab, and settings are kept.")
            with ui.row():
                ui.button("Cancel", on_click=lambda: dialog.submit("cancel")).props("flat")
                ui.button("Reset", color="red", on_click=lambda: dialog.submit("reset"))
        if await dialog == "reset":
            async with runtime.pipeline_lock:
                db.clear_messages(user_id)
                db.clear_summaries(user_id)
            ui.notify("Conversation reset (profile & vocab kept).", type="warning")
            _content.refresh()

    with ui.row().classes("items-center gap-2"):
        ui.button("Reset conversation", on_click=_reset, color="red").props("outline")
        ui.label("Clears messages + summaries; keeps profile, vocab, settings.").classes(
            "text-xs text-gray-500"
        )

    if not msgs:
        ui.label("No messages yet.").classes("text-gray-500 mt-2")
        return

    with ui.column().classes("w-full gap-1 mt-2"):
        for m in msgs:
            is_user = m["role"] == "user"
            content = m["content"]
            who = "you" if is_user else "bot"
            with ui.card().classes("w-full"):
                with ui.row().classes("items-center justify-between w-full"):
                    ui.label(f"{who} · {m['created_at'][:19]}").classes("text-xs text-gray-500")
                    if is_user and content != "[START]":
                        ui.button(
                            "Correct", on_click=_make_correct(user_id, content)
                        ).props("flat dense")
                    elif not is_user:
                        ui.button(
                            "Translate",
                            on_click=_make_translate(
                                user_id, m["id"], content,
                                m["translation"], m["translation_lang"], native,
                            ),
                        ).props("flat dense")
                ui.label(content).classes("text-sm whitespace-pre-wrap")


def _aid_dialog(title: str, original: str, result: str) -> None:
    """Show a one-off aid result (correction / translation) in a pop-up."""
    with ui.dialog() as dialog, ui.card().classes("max-w-xl"):
        ui.label(title).classes("text-lg font-semibold")
        ui.label(original).classes("text-xs text-gray-500 whitespace-pre-wrap")
        ui.separator()
        ui.label(result).classes("whitespace-pre-wrap")
        ui.button("Close", on_click=dialog.close).classes("mt-2 self-end")
    dialog.open()


def _make_correct(user_id: int, text: str):
    """Click-handler: feedback on the learner's own message (always a live call)."""

    async def _handler() -> None:
        ui.notify("Checking…")
        try:
            result = await aids.correct(runtime.provider, user_id, text)
        except Exception:
            logger.exception("correct aid failed")
            ui.notify("Failed — check the logs.", type="negative")
            return
        _aid_dialog("Correction", text, result)

    return _handler


def _make_translate(
    user_id: int,
    message_id: int,
    text: str,
    cached: str | None,
    cached_lang: str | None,
    native: str,
):
    """Click-handler for Translate (PROJECT.md §5.23).

    Serves the cached translation for free when it's already in the current default
    language; otherwise (never translated, or the default language changed) it makes one
    round trip and overwrites the cache.
    """

    async def _handler() -> None:
        if cached and cached.strip() and cached_lang == native:
            _aid_dialog("Translation", text, cached)  # cache hit — no API call
            return
        ui.notify("Translating…")
        try:
            result = await aids.translate(runtime.provider, user_id, text)
        except Exception:
            logger.exception("translate aid failed")
            ui.notify("Failed — check the logs.", type="negative")
            return
        db.set_message_translation(message_id, result, native)
        _aid_dialog("Translation", text, result)

    return _handler


def _make_retranslate(user_id: int, vocab_id: int, term: str, native: str):
    """Click-handler: re-translate a stale vocab note into the current default language."""

    async def _handler() -> None:
        ui.notify("Retranslating…")
        try:
            result = await aids.translate(runtime.provider, user_id, term)
        except Exception:
            logger.exception("vocab retranslate failed")
            ui.notify("Failed — check the logs.", type="negative")
            return
        vocab.set_note(vocab_id, result, native)
        ui.notify("Updated.", type="positive")
        _content.refresh()

    return _handler
