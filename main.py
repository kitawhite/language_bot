"""Entry point (step 3): one process runs the Telegram bot AND the GUI window.

The bot's polling runs as a background task on the GUI server's asyncio loop
(not the blocking ``run_polling``), so both share the loop, ``db.py``, and the
global lock (PROJECT.md §5.20). The GUI is a native desktop window via pywebview
(set ``GUI_NATIVE=0`` for a browser tab instead).
"""
from __future__ import annotations

import logging

from nicegui import app as nicegui_app
from nicegui import ui
from telegram.ext import Application, MessageHandler, filters

import gui.app  # noqa: F401 — importing registers the GUI page route
from bot import config, db, runtime
from bot.handlers import handle_update
from bot.llm import factory

logger = logging.getLogger(__name__)


def _build_application() -> Application:
    application = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()
    # Catch text and commands so first contact (incl. tapping Start) is recorded.
    application.add_handler(MessageHandler(filters.TEXT | filters.COMMAND, handle_update))
    return application


async def _start_bot() -> None:
    app = runtime.application
    await app.initialize()
    await app.start()
    await app.updater.start_polling(allowed_updates=["message"])
    logger.info("Telegram bot polling started")


async def _stop_bot() -> None:
    app = runtime.application
    if app is not None:
        try:
            if app.updater and app.updater.running:
                await app.updater.stop()
            if app.running:
                await app.stop()
            await app.shutdown()
        finally:
            logger.info("Telegram bot stopped")
    db.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config.validate()
    db.init_db(config.DB_PATH)

    # Build whichever provider the GUI has selected (defaults to Claude, keyed from
    # .env if present). None just means "not configured yet" — the GUI can set one.
    runtime.provider = factory.load_active()
    if runtime.provider is None:
        logger.warning("No AI provider configured yet — set one in the GUI Settings.")
    runtime.application = _build_application()

    nicegui_app.on_startup(_start_bot)
    nicegui_app.on_shutdown(_stop_bot)

    logger.info(
        "Launching GUI (native=%s, port=%s) + Telegram bot…",
        config.GUI_NATIVE,
        config.GUI_PORT,
    )
    ui.run(
        native=config.GUI_NATIVE,
        title=config.GUI_TITLE,
        port=config.GUI_PORT,
        reload=False,
        show=not config.GUI_NATIVE,
    )


if __name__ == "__main__":
    main()
