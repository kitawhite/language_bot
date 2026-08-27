# Language Bot — Steps 1–6

Build progress against [PROJECT.md](PROJECT.md) §10. A Telegram persona that chats
**in your target language** with SQLite persistence, a local **desktop control
panel** (onboarding, settings, vocab, memory, history), spaced-repetition vocab,
tiered long-term memory, human-like **multi-bubble replies**, and one-off
**Correct/Translate** actions. One `python main.py` launches the GUI window **and**
the Telegram bot in a single process. Only the ping seams (step 7) remain.

## Setup

1. **Create a Telegram bot.** Message [@BotFather](https://t.me/BotFather), send
   `/newbot`, follow the prompts, and copy the token.

2. **Install** (Python 3.10+):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Add your secrets:**
   ```bash
   cp .env.example .env
   ```
   Then open `.env` and fill in `TELEGRAM_BOT_TOKEN` (required). The AI provider and
   its API key are chosen in the GUI (see **Choosing a provider** below); an
   `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` in `.env` is used as a fallback if present.

4. **Run:**
   ```bash
   python main.py
   ```
   A desktop window opens (the control panel) and the bot starts polling.

## First-run flow

1. The window shows **"link Telegram."** Open Telegram, find your bot, and tap
   **Start** (or send any message). The bot records your account silently — it won't
   reply yet (Telegram stays chat-only).
2. The window detects the link and shows the **setup form**. Fill in your persona and
   language/level, then click **Finish setup**.
3. Your persona sends you a first message on Telegram. Chat away — it replies in your
   target language, in character.

After setup, the same window is your **Settings** panel; edits apply to the next reply.

## Choosing a provider (PROJECT.md §5.24)

The **Settings** tab has an **AI provider** section — pick one and hit **Test
connection**, then **Save** (it switches live, no restart):

- **Anthropic (Claude)** — paste your key from the Anthropic console. Default models
  `claude-sonnet-5` (chat) / `claude-haiku-4-5` (compaction).
- **OpenAI** — paste your OpenAI key. Defaults `gpt-4o` / `gpt-4o-mini`. (Installs the
  `openai` package — already in `requirements.txt`.)
- **Local (Ollama)** — no key, offline, free. Install [Ollama](https://ollama.com)
  (`brew install ollama`), pull a model (e.g. `ollama pull qwen2.5`), make sure it's
  running, then choose **Local (Ollama)** and pick your model from the list. Quality is
  model-dependent and below the API providers, especially for nuanced correction.

Keys are stored **locally** in the SQLite DB, and each provider's settings are
remembered when you switch.

## Notes

- **All control is in the GUI.** Telegram is chat-only — no slash-commands (PROJECT.md
  §5.19). Settings, onboarding, and (later) data views live in the desktop window.
- **Native window** via pywebview. If it misbehaves on your machine, run with
  `GUI_NATIVE=0 python main.py` to use a browser tab instead (default port 8080).
- **Persistence.** Everything is stored in SQLite at `data/languagebot.sqlite`
  (override with `DB_PATH`): settings, the conversation buffer, vocab, and memory.
- **Memory (step 5).** The persona keeps a per-message-flat memory: a rolling raw
  buffer, occasional **summaries** of older chat, and a durable **profile** of facts
  about you (rewritten as it learns, so stale facts get corrected/dropped). When the
  buffer overflows, a cheap background pass (Claude Haiku) compacts the oldest turns.
  See and edit both in the **Memory** tab; the **History** tab shows the raw log and
  has a "Reset conversation" button (keeps profile, vocab, settings).
- **Vocab (step 4).** Words the persona notices you fumble are stored with spaced
  repetition (intervals `1, 3, 7, 16, 35, 70` days; a re-fumble resets to day 1) and
  quietly resurface in chat when due. Review, edit, reset, delete, or add words by
  hand in the **Vocab** tab of the control panel.
- **Multi-bubble + aids (step 6).** The persona texts like a person — sometimes a
  burst of short bubbles with typing indicators and natural pauses. In the **History**
  tab, hit **Correct** on one of your messages for feedback, or **Translate** on a
  persona message to see it in your language; results show in the GUI (never in
  Telegram). **Correct** quietly feeds your vocab list. Glossing is level-adaptive.
- **Cached translations (§5.23).** Each persona reply is translated **once, up front**,
  so **Translate** is normally instant and free — no call per click. Changing your
  default language marks old translations stale; pressing **Translate** (or a per-word
  **Retranslate** in the Vocab tab) refreshes just that item with one call.
- **Burst-friendly input (§5.17).** Fire off several quick texts and the persona waits
  a moment, groups them, and replies once — instead of answering each line. Tune the
  wait (default 3s) and the max messages per burst in the **Messaging** section of
  **Settings**; set the max to 1 to turn buffering off.
# language_bot
