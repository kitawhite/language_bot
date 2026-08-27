# Simple Language Bot — Project Spec

A Telegram chatbot that role-plays a persona (friend, partner, teacher, …) and
talks with the user **in the language they're learning**, pitched to their level,
as an immersive way to learn. Claude is the brain. A **local desktop GUI** is the
control panel for all settings and data; Telegram is a **chat-only** channel.

This file is the **single source of truth** for the design. Keep it current as we
refine.

---

## 0. Guiding constraints (v1)

Four constraints shape every decision below:

- **Local-first.** All data and all automation run **on the user's own machine**.
  No cloud database, no automation/orchestration platform.
- **Claude's API is the only external service.** It's the one thing we can't run
  locally. Telegram is kept as the messaging transport — a channel to the user,
  not infrastructure we're outsourcing. (See 5.1.)
- **Single user (you).** Built for one user, but the schema stays multi-user-ready
  so opening it up later is mechanical, not a rewrite. (See 5.9.)
- **All control is in the GUI; Telegram is chat-only.** Settings, onboarding, and
  all viewing/editing of data happen **only** in the local desktop GUI. Telegram
  carries persona conversation and **no commands** at all. (See 5.19.)

Everything the original design gestured at for *cloud scaling* — Postgres, Redis,
webhooks, EC2 — is explicitly **not** part of v1. It survives only as a far-future
"if this ever goes multi-tenant" note (see §11), never as an active plan.

---

## 1. Core experience

- In the **GUI**, the user sets up a **persona** (name, personality, backstory,
  relationship) and a **learning target** (language, dialect, CEFR level, native
  language). Onboarding is a GUI flow.
- On **Telegram**, Claude role-plays that persona, **always replying in the target
  language**, pitched to the user's level, using **comprehensible input** — at low
  levels, short high-frequency sentences with brief inline L1 glosses that taper
  away as the user advances (see 5.11). The persona texts **like a person** —
  sometimes one message, sometimes a burst of short bubbles mixed with a longer one
  (see 5.22).
- **Two voices are kept separate:** the *persona* (Telegram) speaks the target
  language; the *app* (the GUI) speaks the user's **native language (L1)** so a
  beginner can actually operate it (see 5.10).
- **Corrections** are handled by a user-chosen mode. Automatic corrections happen
  inline in the chat; on-demand correction is a GUI action (see 5.5).
- **Vocabulary** the user fumbles is tracked and resurfaced later via spaced
  repetition — for free, riding along on the normal reply (no extra Claude call).
- The persona **remembers** the user over time via a **bounded, tiered memory**
  system whose per-message cost does **not** grow as the relationship ages.
- The **GUI** is the window into all of this: settings, profile, vocab, and
  conversation history — viewable, and (except raw history) editable (see 5.21).

### Recurring structural pattern
The whole system is the same shape twice: a small fast **working buffer** plus
curated durable **stores** (profile, vocab), with periodic **compaction** moving
signal from the buffer into the stores. Vocabulary and long-term memory are this
same pattern applied to two different things.

---

## 2. Scope

### In scope (v1 — "a working bot")
- Reactive Telegram conversation (user messages → persona replies), **chat-only**.
- Human-like **multi-bubble** persona replies (mixing short/long, typing
  indicators; see 5.22), and inbound burst debounce (5.17).
- Comprehensible-input scaling + automatic inline L1 glosses.
- Vocabulary tracking with spaced repetition.
- Tiered memory with automatic compaction.
- A **local desktop GUI** (macOS for now) that is the sole surface for:
  onboarding, all settings, on-demand Correct/Translate, vocab review, and viewing
  all data (profile, vocab, history, summaries) with curation of profile & vocab.
- A single persona **kickoff** greeting right after GUI onboarding (reuses the
  `[START]` path; see 5.12).

### Deferred (explicitly OUT of scope for v1, but seams are wired)
- **Proactive pings** (persona messages first at intervals, respecting active /
  quiet hours). Deferred until the bot lives on an always-on machine. The
  *schema and pipeline seams* are built now so it drops in without rework
  (see 5.1/5.4).
- **Local-LLM backend** (e.g. Ollama / llama.cpp) as an alternative to Claude.
  The LLM sits behind a provider interface now; only the Claude provider is built
  (see 5.8).
- **GUI ↔ bot process split** for the always-on future (GUI on the laptop, bot on
  the always-on box). v1 runs both in one process; `db.py` stays the clean seam
  (see 5.20).

### Not in v1
- Cost controls / per-user rate caps / monetization / model tiering.
- Persona-sent images (dropped). User-sent photos to react to (maybe later).
- Voice messages (STT/TTS) — strong phase-2 feature.
- Multi-user scaling concerns, analytics dashboards.
- Full L1 localization of the GUI chrome (v1 ships English chrome; see 5.10/§11).

---

## 3. Tech stack & transport

- **Telegram** via a BotFather bot — the chat-only messaging channel (kept; 5.1).
- **Python** backend, **async** (`asyncio`).
  - **`python-telegram-bot`** (async): long polling (`getUpdates`), run as a
    background task (not the blocking `run_polling`) so it shares the loop with the
    GUI server (see 5.20).
  - **Long polling** for dev *and* v1 — no webhooks, no tunnel. Handler logic is
    written transport-agnostic so a later webhook switch is mechanical.
- **Local desktop GUI** — a Python-driven local UI (e.g. **NiceGUI**, or
  FastAPI+HTMX) served in-process and shown as a **native app window** via a
  webview wrapper (pywebview). Runs in the **same process** as the bot, sharing
  `db.py` and the global lock (see 5.20). Toolkit is swappable.
- **SQLite** via Python's **built-in `sqlite3`**, one local file, for all storage.
  - Chosen over CSV deliberately (see 5.2). Read/written by both the bot pipeline
    and the GUI, serialized by the global lock for mutations.
  - Schema kept Postgres-clean so a future migration would be mechanical — but that
    migration is *not* a v1 goal.
  - Called synchronously and directly: queries are sub-millisecond and there's one
    user. No `aiosqlite` in v1.
- **Claude** (Anthropic API) is the brain, reached through the official
  **`anthropic` SDK**, behind a **provider interface** (see 5.8).
  - Conversation model (default): **`claude-sonnet-5`** — strong multilingual,
    snappy, sensible cost. Configurable in the GUI.
  - Compaction model (default): **`claude-haiku-4-5`** — cheap, occasional.
    Configurable.
  - `claude-opus-5` available for higher quality; model ids are config tunables.
  - **Structured outputs** (not prefill) for the machine-readable parts (see 5.7).

---

## 4. High-level architecture

**One process, two surfaces.** `main.py` starts the Telegram bot's polling as a
background task *and* the local GUI server, both on the same `asyncio` loop,
sharing `db.py` and the global lock.

**Reactive chat (Telegram):** long-poll delivers message → debounce burst →
acquire the global lock → assemble prompt (settings + memory + due vocab) → call
the LLM provider → receive structured `{messages, vocab}` → store → send the reply
bubbles (typing indicators + human-like delays; see 5.22). No commands are handled —
only conversational messages.

**Control & data (GUI):** onboarding, settings edits, profile/vocab curation, vocab
review, and on-demand **Correct/Translate** actions. Data mutations acquire the
same global lock so a GUI edit can't race a mid-compaction write. On-demand
Correct/Translate fire one-off LLM calls (a `/correct`- or `/translate`-style
one-off block injected into Prompt A) and show the result **in the GUI**, never in
the Telegram chat.

**Proactive (bot-initiated) — deferred, seams wired.** When built, a background
"clock" loop finds users whose `next_ping_at` has passed within active hours and
feeds the **same** pipeline a synthetic `[START]` message. In v1 the loop isn't
run, but the column, the `[START]` path, and the timezone / active-hours settings
all exist.

**Kickoff:** completing GUI onboarding fires one synthetic `[START]` immediately,
so the persona greets the user first on Telegram. Uses the ping seam without
running the clock.

---

## 5. Key design decisions (with rationale — preserve the *why*)

### 5.1 Telegram stays; "only Claude external" means no cloud DB / no platform
"Claude's API is the only external tool" is about not outsourcing **infrastructure**
we could run locally — a cloud database, an automation/orchestration platform.
Telegram is a **messaging channel to the user**, and it's what makes the "a friend
is texting you" immersion work (real phone notifications, chatting from anywhere).
So Telegram is kept. The rule still kills: hosted DBs, automation platforms, and
the whole cloud "scaling path."

### 5.2 SQLite over CSV — relational, updated-in-place, queryable
A local `.sqlite` file fully satisfies "held locally," and for this workload it's
strictly more efficient than CSV:
- The data is **relational and updated in place**, not append-only. The Tier-3
  profile is read-modify-**write**; vocab rows get `next_review` bumped and
  intervals reset. CSV has no in-place update — every edit rewrites the whole file
  and a crash mid-write corrupts it.
- We need **queries CSV can't do**: "vocab due where `next_review <= now`", "last N
  messages for this user, ordered." CSV means loading everything into Python and
  filtering by hand, every message.
- We need a **unique `(user_id, term)`** constraint and **transactions** so a
  half-finished compaction can't leave torn state. SQLite gives both for free.
- `sqlite3` is **built into Python** — zero extra dependency, exactly like CSV.

CSV's only edge is "open it in Excel." The GUI already gives a nicer view; if a
raw export is ever wanted, we add a small vocab→CSV export — but the *store* is
SQLite.

### 5.3 Local-first, portable, crash-safe hosting
Runs on the user's own machine. **Laptop / on-demand now (this MacBook), always-on
box later**. Nothing assumes a specific machine; migrating is a deploy step, not a
code change. The clock is crash-safe by design (schedule lives in `next_ping_at`
data, not a sleeping process — see 5.4), so moving to an always-on box is what
*activates* reliable proactive pings later.

### 5.4 Random ping interval lives in DATA, not a sleeping process *(deferred)*
A script that `sleep`s for a random duration holds the schedule in memory — a
restart/redeploy/reboot silently loses it and pings stop unnoticed.
**Chosen:** compute a random wait, convert to a concrete `next_ping_at`
timestamp, store it. A dumb 60-second background loop reads the timestamp.
Crash-safe: on restart it just resumes.
- **Catch-up policy:** if windows were missed (bot offline), fire **at most one**
  catch-up ping, then reschedule. Never spam.
- **Active hours checked at fire time**, not just at schedule time — a ping that
  comes due at 3am is deferred to the next active window.
- *v1 status:* the column and settings exist; the loop is not run until the bot is
  on an always-on machine.

### 5.5 Immersion vs. correction — the central tension
A persona that corrects every sentence kills immersion; one that never corrects
doesn't teach. **Chosen:** a user-selected `correction_mode`, applied automatically
and inline in the persona's reply:
- **recast** — stay in character, naturally recast errors the way a native would
  ("oh, you mean ___?"). Immersion first. *(default)*
- **tutor** — stay in character, then briefly + explicitly flag mistakes.
- **off** — pure immersion, no corrections.
Even in tutor mode, correct the most important 1–2 errors, not every error
(avoids red-ink walls). This is prompt-driven behavior — it's part of the persona's
message, so it stays in the Telegram chat.
Plus an on-demand **Correct** action **in the GUI**: explicit feedback on a chosen
message, injected as a one-off block into Prompt A, result shown in the GUI —
without permanently breaking the persona and without polluting the chat.

### 5.6 No persona-sent images in v1
The API generates text, not images; persona "selfies" get uncanny. Dropped to
keep v1 focused. (User-sent photos to react to may return later.)

### 5.7 Structured outputs (prefill is gone)
The pipeline depends on cleanly splitting the user-facing message from machine
metadata (vocab). The original plan prefilled the assistant turn with `<message>\n`
and parsed tags — but **assistant prefill now returns a 400 on every current
model** (Opus 5, Opus 4.8, Sonnet 5, the whole 4.6+ family), so that scheme is
dead.
**Chosen:** **structured outputs** (`output_config.format` + `client.messages.parse()`).
The provider returns a schema-validated object:
- Prompt A → `{ "messages": [<string>, …], "vocab": [ {term, type, note}, … ] }`
  — `messages` is a list of 1–N chat bubbles (see 5.22).
- Prompt B → `{ "summary": <string>, "profile": <string> }`.
Benefits: no regex, no broken tags, and a malformed vocab entry can never corrupt
the user-facing message(s). Telegram posts finished messages (no token streaming to
the user), so we lose nothing by producing a complete object. Each bubble is short
(~300 chars), so `max_tokens` truncation isn't a real risk.
- **Defensive, non-blocking handling:** send the `messages` bubbles first; process
  `vocab` in a try/except and drop bad entries individually. A vocab failure must
  **never** block or delay the user's reply.
- **Malformed-output resilience:** models occasionally emit invalid JSON (a stray
  trailing comma, e.g. `{"messages": [], }`) or an empty object, which makes
  `messages.parse` raise `ValidationError`. Since generations vary, the Claude
  provider **retries** the call (`_MAX_PARSE_ATTEMPTS`) before giving up. On the chat
  path a final failure **soft-degrades to an empty reply** (the caller then sends a
  gentle "didn't catch that — try again?"), never an error bubble or an ERROR-level
  crash; compaction/aid raise on exhaustion (compaction is swallowed upstream by
  `maybe_compact`). The Ollama provider has the analogous graceful fallback (5.24).

### 5.8 The LLM sits behind a provider interface
V1 talks only to Claude, but the pipeline asks a **provider** for a structured
reply — it never calls the SDK directly. This wires the seam for a future
**local-LLM backend** (Ollama / llama.cpp) without building it now.
- The interface expresses *intent* ("give me the structured `{message, vocab}` for
  this prompt"). Claude-specific mechanics — structured-output config, prompt
  caching — are implementation details **inside** the Claude provider.
- A local backend would satisfy the same intent its own way (JSON mode / grammar /
  instruct-and-parse), and simply wouldn't implement caching.
- Model ids and the effort setting are config tunables, editable in the GUI.

### 5.9 Single-user runtime, multi-user-ready schema
Built for one user (you). That collapses the concurrency design: a single **global
`asyncio.Lock`** around the whole "read state → call LLM → write state" cycle,
instead of a per-user keyed lock-map. Everything is still keyed by `user_id` in the
DB, so opening the bot to others later is a mechanical change (swap the global lock
for a keyed lock), not a rewrite.

### 5.10 Two voices: persona in target language, GUI chrome in L1
A beginner can't operate an app that speaks a language they're still learning. So:
- **Persona roleplay (Telegram)** → the **target language** (with scaffolding, 5.11).
- **App chrome (the GUI)** — onboarding, settings, buttons, errors → the user's
  **native language (L1)**.
Because onboarding and settings live in the GUI (not Telegram), there's no
"bootstrap language" problem — the GUI just renders in the chosen L1. Chrome is a
**static localized strings table**, not LLM-generated (reliability, cost). *v1
ships English chrome*; which additional L1s to localize is an open scoping item
(§11).

### 5.11 Comprehensible input + adaptive glosses + on-demand translate
"Always reply in the target language" is noise to an A1 learner. So Prompt A
instructs **level-matched comprehensible input**, applied automatically in every
persona reply (it's message content, so it stays in the Telegram chat):
- At **A1–A2**: short, high-frequency sentences; brief inline **L1 glosses** in
  parentheses for words the learner likely doesn't know.
- Glossing **tapers** as level rises; by **B1+** the persona avoids L1 unless asked.
- No extra calls, no extra round-trips.
Plus an on-demand **Translate** action **in the GUI**: re-render a chosen persona
message in L1, injected as a one-off block into Prompt A, result shown in the GUI.
Using it is also a vocab signal (see 5.13).

### 5.12 Persona greets first after GUI onboarding
Completing onboarding in the GUI fires one synthetic `[START]` so the persona opens
with a level-pitched greeting on Telegram and the user has something to reply to.
Reuses the ping seam (5.4) without running the clock.

### 5.13 Vocabulary tracking + SRS, piggybacked (no extra Claude call)
- **Extraction** rides along on the reply: the structured output includes a
  `vocab` array of words the user **fumbled** — plus any word the user hit
  **Translate** on in the GUI (if they needed a translation, they didn't know it →
  high-signal). *Not* every new word the persona uses (that would flood the list).
  Marginal token cost, zero extra round-trips.
- **Scheduling** is arithmetic, no AI. Each tracked word has a `next_review`
  timestamp; due words are those whose timestamp has passed. Intervals:
  `1, 3, 7, 16, 35, 70` days. Fumbling a word again resets it to day 1.
- **Reintroduction** is nearly free: due words are injected into the next prompt
  ("try to naturally use: X, Y") so the persona resurfaces them right as the user
  is about to forget. Injecting a due word advances its schedule. This is automatic
  and happens inline in the chat; manual review is a GUI surface.

### 5.14 Tiered memory — steady-state cost must not grow with relationship age
A 6-month-old chat must cost the same per message as a 1-week-old one. Claude is
stateless, so context is replayed every call; unbounded memory ⇒ cost grows with
age. Two kinds of memory are separated:
- **Episodic** (what we talked about) decays → should *shrink*.
- **Semantic** (durable facts: name, has a dog Max, exam in June) → should
  *persist crisply*.
One ever-growing summary file was **rejected**: facts get buried in filler and a
50KB memory replayed every call is as expensive as raw history.

**Three tiers:**
1. **Working buffer (Tier 1)** — last N raw turns, verbatim, replayed every call
   as the API `messages` array (real alternating user/assistant turns).
2. **Session summaries (Tier 2)** — on buffer overflow, the oldest chunk is
   summarized to prose and the raw turns dropped. Low priority; only the last few
   kept, older fall off.
3. **Curated profile (Tier 3)** — durable facts. **Updated, not appended.**

### 5.15 The profile is READ-MODIFY-WRITE, not append-only
Append-only ⇒ contradictions ("lives in Tokyo" … later … "moved to Osaka" — both
stuck). Instead, at compaction Claude gets *current profile + recent
conversation* and outputs a **revised, complete** profile — correcting what
changed, adding what's new, evicting the least-important fact if over budget. One
Claude call, only at compaction (not per message). Bounded forever
(~30 facts / ~500 tokens). The GUI can also curate this profile by hand (5.21).
**Stale time-bound facts:** contradictions get corrected because the model sees
them, but a fact that silently ages out ("exam in June", now August) is never
contradicted — so Prompt B is told to treat clearly-past, no-longer-relevant facts
as prime eviction candidates. There's no separate expiry metadata; budget eviction
+ this nudge + GUI curation handle it.

### 5.16 Global lock
The Tier-3 profile is read-modify-write, so two concurrent events (a reply
mid-flight while a compaction runs, a future ping firing, **or a GUI edit**) could
read the same profile and the second write clobbers the first → lost facts.
SQLite's write serialization does **not** save us (the stale read happened earlier).
**Chosen:** a single application-level **global `asyncio.Lock`** around the whole
"read state → call LLM → write state" cycle. Because the GUI runs in the same
process (5.20), its mutations acquire the same lock. Single user, so one lock is
enough (5.9); the interface stays identical if we later key it by `user_id`.

### 5.17 Inbound burst coalescing (message debounce)
Real people fire several short texts in a row. Replying per-message feels robotic
and wastes calls. **Chosen:** hold inbound text in a per-chat buffer and debounce —
after a text arrives, wait a short **window** (default **3s**); each further text
**resets** the timer; the buffer flushes when the window elapses **or** it reaches a
**max message count** (default 5), whichever comes first. The flushed texts are joined
(newline-separated) into **one** user turn and processed once (`process_turn`), so the
persona replies a single time to the whole burst.
- **Configurable, live:** both the window seconds and the max are per-user `Settings`
  fields edited in the GUI (clamped: window 0–15s, max 1–10) and read on every message,
  so changes apply with no restart. Max = 1 disables buffering (each text answered on
  its own); window = 0 flushes on the next tick.
- **Queue, don't interrupt:** texts that arrive while the persona is still *sending* a
  previous reply are **not** interrupted — they accumulate into the next burst, which
  waits for the current reply to finish. Enforced by `runtime.turn_lock`, held across
  the whole `typing → process_turn → send_bubbles` sequence and sitting *outside* the
  pipeline lock (5.16), so the two never deadlock.
- **Silent while buffering:** no typing indicator until the burst actually flushes and
  the model is called — matching how a real chat looks while you're mid-thought.
- **Mechanics:** the debounce is a `loop.call_later` handle (cancel = clean unschedule);
  the callback drains the buffer synchronously (atomic vs. inbound texts) then launches
  the reply task. Buffer state is in-memory only — a restart mid-window drops an
  unflushed fragment (nothing half-written to the DB). Lives in `bot/burst.py`; the
  Telegram handler just calls `burst.submit(...)` and returns. The `[START]` kickoff
  (5.12) calls the pipeline directly and is unaffected.

### 5.18 Prompt caching (Claude provider only)
The system prompt prefix (persona + settings + profile + summaries) is stable
across a conversation → marked with `cache_control` so the stable prefix is cached
(cuts input cost per message). Volatile bits (due vocab, one-off Correct/Translate
blocks) live in a separate, uncached block. Verify with
`usage.cache_read_input_tokens`. This is an optimization **inside the Claude
provider** (5.8); a local backend simply won't implement it.

### 5.19 The GUI is the sole control & data surface; Telegram is chat-only
All settings, onboarding, on-demand aids, and data viewing/editing live in the
GUI. Telegram carries **only** persona conversation — **no slash-commands at all**.
- **Why:** one authoritative control surface (no drift between a Telegram menu and
  the GUI), and a Telegram channel kept purely immersive — no L1 menus or English
  command output breaking character.
- **What stays in chat** is only *automatic, prompt-driven* persona behavior:
  recasts/tutor corrections (5.5), inline glosses (5.11), and vocab reinforcement
  (5.13) — all message content, not commands.
- **Accepted tradeoff:** getting an on-demand correction/translation while chatting
  on your phone requires the laptop GUI; the automatic inline glosses soften this.

### 5.20 Single process: bot polling + GUI server share loop, DB, and lock
The Telegram bot (polling as a background task) and the GUI server run on **one
`asyncio` loop in one process**, sharing `db.py` and the global lock. This makes
GUI edits and bot writes serialize cleanly and keeps one authoritative code path to
the data.
- **Why not separate processes now:** cross-process SQLite concurrency + a
  settings-reload signal is avoidable complexity for a single-user testing tool.
- **Future split:** when the bot moves to an always-on box and the GUI stays on the
  laptop, they become separate processes on different machines. `db.py` is the
  clean seam (the GUI would then talk to the bot via a small local API or a shared
  network DB) — kept mechanical, built later (§11).

### 5.21 GUI data scope — control panel, curate memory, read-only history
The GUI can view everything and edit with care proportional to risk:
- **Settings** (persona, language/learning, engagement): full edit. This is the
  settings surface.
- **Profile (Tier 3):** view + edit/delete individual facts (fix a wrong memory).
- **Vocab:** view + edit/delete + reset schedule + manual add.
- **Conversation history (Tier 1) + summaries (Tier 2):** **read-only**, with a
  "reset conversation" escape hatch. Hand-editing raw turns/summaries would desync
  the working buffer and compaction logic, so it's disallowed.
- The conversation view hosts the **Correct** and **Translate** actions (5.5/5.11).

### 5.22 Outbound multi-bubble replies (companion to 5.17's inbound debounce)
Real people text in bursts — a short reaction, a follow-up, then a longer thought —
not one tidy paragraph. So the persona can reply as **several bubbles**, mixing
short and long:
- **Schema:** Prompt A returns `messages: string[]` (1–N bubbles) from one LLM call
  (5.7). One long reply is just a single-element list.
- **Sending:** each bubble is a separate Telegram message, preceded by a `typing…`
  indicator and a delay **proportional to the bubble's length**, so it reads as
  composed rather than dumped.
- **When to split** is persona-driven, tied to the `texting_style` / `chattiness`
  settings; a `max bubbles per reply` tunable caps it.
- **Concurrency:** the global lock (5.16) is held across the whole burst, so a user
  message arriving mid-stream just debounces (5.17) and is handled after the persona
  finishes.

### 5.23 Eager, cached translations (kill the per-click cost of Translate)
The GUI **Translate** button (5.11) previously fired a fresh Claude call on every
click. Instead, translations are produced **eagerly and cached**, so the button is
normally a free cache hit:
- **Source:** Prompt A returns a `translation` field alongside `messages`/`vocab`
  (5.7) — a natural L1 rendering of the whole persona message — generated inline in
  the same call. Vocab items already carry their L1 meaning in `note`; that note **is**
  the cached translation of the term (no separate field).
- **Storage:** the translation is cached on the row it belongs to — `messages.translation`
  (+ `translation_lang`) and `vocab.note` (+ `note_lang`, see 7). Each cache records the
  native language it was written in.
- **Staleness = language change only.** The translation is context-free, so it never
  drifts. The single case that invalidates a cache is the user **changing their default
  (native) language**: the stored `*_lang` no longer matches. There is **one** cache slot
  per item (not one-per-language), matching the single-user default-language assumption.
- **Re-translation is lazy and explicit.** On a stale/missing entry: pressing **Translate**
  on a message does one round trip and overwrites `messages.translation`; a stale vocab
  note shows a per-item **Retranslate** action that does one call for that word only. No
  bulk re-translation is ever triggered automatically.
- **No vocab churn.** Because translations are cached and the vocab signal is captured
  eagerly on the conversation turn, the Translate/Retranslate paths **do not** record
  vocab (only **Correct**, which inspects the learner's own message, still does).

### 5.24 Pluggable providers: Claude / OpenAI / local Ollama
The LLM sits behind the provider interface (5.8); v1 now ships three implementations,
chosen in the GUI:
- **Anthropic (Claude)** and **OpenAI** — API providers; each needs an API key.
  OpenAI uses the SDK's structured `parse` (Pydantic `response_format`), the direct
  analog of the Claude path. The `openai` package is **lazy-imported** so Claude/Ollama
  users don't need it installed. **OpenAI is currently disabled in the GUI**
  (`ENABLED_PROVIDERS = ("claude","ollama")`) — the code stays intact; re-enabling is a
  one-line change. Claude's model + compaction-model fields are **dropdowns of real
  model IDs** (`factory.CLAUDE_MODELS`, from the claude-api skill, excluding invite-only
  Mythos) so a non-existent chat model can't be selected.
- **Local (Ollama)** — keyless, offline, free. Talks to a local Ollama server (default
  `http://localhost:11434`) over its **native `/api/chat`**, passing our Pydantic schema
  as the `format` constraint (llama.cpp grammar) so a smaller model is forced to
  schema-shaped JSON. Because local models are least reliable at this, every call has a
  **graceful fallback**: if the JSON still fails to validate, conversation/aid degrade to
  a single plain bubble (compaction just raises and is skipped). The GUI lists pulled
  models from `/api/tags` and offers a **Test connection**. The user installs Ollama and
  `ollama pull`s a model separately; quality is model-dependent and below Claude/GPT-4.
- **Config & storage:** provider choice + **per-provider** settings (key / model /
  compaction model / base URL) persist in the DB (`app_config` + `provider_config`, keys
  in plaintext — single-user, local, gitignored). Switching **remembers each provider**.
  Effective config = stored value, else per-provider default, with the API key falling
  back to `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` from `.env` (backward-compatible).
- **Lifecycle:** `factory.load_active()` builds the selected provider at startup;
  **Save** in the GUI rebuilds `runtime.provider` **live** (no restart). `config.validate()`
  no longer requires a provider key at boot; if none is usable, chat replies with a
  "set one up in the app" notice instead of crashing.

---

## 6. The two prompts

The LLM is called in two roles. Both use **structured outputs** (5.7).

### Prompt A — CONVERSATIONAL (every user message; and every ping, once built)
Sent as the `system` prompt (stable block cached + volatile block uncached). The
working buffer is sent as the API `messages` array (real alternating turns),
followed by the new incoming message — or the literal `[START]` for a ping /
kickoff. When a GUI **Correct** or **Translate** action fires, its one-off request
block is added to the volatile section. The response is a schema-validated
`{messages, vocab}` object; the backend sends each bubble as its own Telegram
message with a typing indicator and a length-proportional delay (5.22).

Covers: who you are (persona) · who you're talking to (learner profile) · how you
speak (target language/dialect/register/level/script + **comprehensible input &
gloss rules** for the learner's level) · automatic correction behavior (mode) ·
one-off Correct/Translate block when present · what you remember (profile +
summaries) · vocab to reinforce (due words) · `[START]` rule · the output schema.

### Prompt B — COMPACTION (occasional, on buffer overflow)
Given current profile + the oldest chunk being archived, returns a schema-validated
object:
1. `summary` — 2–3 sentence summary of the chunk.
2. `profile` — the **complete revised** profile (add new, correct changed — don't
   keep both — ≤30 facts / ~500 tokens, evict least important if over, and prefer
   evicting clearly-past, no-longer-relevant time-bound facts — see 5.15).

---

## 7. Data model (SQLite, single local file)

- **users** — `user_id` (Telegram chat id, PK), `created_at`, `onboarded`,
  `onboarding_step`, `settings_json`, `profile`, `next_ping_at`, `paused`.
- **messages** (Tier 1 working buffer) — `id`, `user_id`, `role`, `content`,
  `translation`, `translation_lang` (cached L1 translation of assistant messages —
  see 5.23), `created_at`.
- **summaries** (Tier 2) — `id`, `user_id`, `content`, `created_at`.
- **vocab** — `id`, `user_id`, `term`, `type`, `note`, `note_lang` (language the
  note/translation is in — see 5.23), `interval_idx`, `next_review`, `created_at`;
  unique `(user_id, term)`.

New columns on an existing DB are added by an idempotent `ALTER TABLE` migration in
`init_db` (`_migrate`), so upgrading never loses data.

Profile (Tier 3) is the `users.profile` text column, rewritten wholesale at
compaction (and hand-editable via the GUI). `next_ping_at` and the timezone /
active-hours settings exist but are unused until pings are activated. Both the bot
pipeline and the GUI read/write this DB; mutations go through the global lock.

Tunables (in `config.py`, most editable in the GUI): buffer size, compaction chunk,
summaries kept, debounce seconds, **max bubbles per reply**, **inter-bubble delay**,
SRS intervals, due-vocab injection count, **model ids**, **effort level** (start low
for chat / medium for compaction — tune in testing).

---

## 8. Settings & GUI surfaces

Settings are edited **only in the GUI**. Full list:

**Persona:** name, gender, age, personality, relationship framing
(friend / partner / teacher / coworker / language_partner — sets register),
location, interests, short backstory, texting style, chattiness (the last two drive
multi-bubble splitting — see 5.22).

**Language / learning:** target language, dialect/variant (e.g. LatAm vs
European Spanish), proficiency (CEFR A1–C2, adjustable — replaces the old
`/harder` `/easier`), **native language (L1)** (drives GUI chrome, explanations,
glosses, *and* anticipating interference errors), register, correction mode
(recast/tutor/off), script/romanization toggle. (Explanation / gloss language = L1.)

**Engagement:** ping frequency/day, fixed vs random interval, timezone, active
hours (stored in v1, used when pings are activated), max message length, pause /
resume, images (off in v1).

### GUI surfaces (v1)
- **Onboarding wizard** (first run, in L1 — English in v1): the ~6–7 *essentials* —
  native language, target language, dialect, CEFR level, persona name, relationship,
  persona gender. Everything else takes a sane default. Completion fires the kickoff
  greeting (5.12).
- **Settings panel:** the full list above.
- **Conversation view:** read-only history, with **Correct** and **Translate**
  buttons per message (result shown in the GUI).
- **Vocab view:** the SRS list (term/type/note/next_review/interval) with review,
  edit/delete, reset schedule, manual add.
- **Profile view:** the Tier-3 facts, view + edit/delete.
- **Summaries view:** read-only Tier-2 summaries; "reset conversation" escape hatch.

**Defaults:** correction mode = recast · ping frequency = 2/day random (inactive in
v1) · active hours = 09:00–22:00 local · script/romanization = on · max length
≈ 300 chars.

**Telegram:** no commands. Persona conversation only.

---

## 9. Code layout

```
main.py                 entry: start bot polling (background task) + GUI server, one asyncio loop
bot/
  config.py             env vars (bot token, API key) + tunables
  util.py               UTC time helpers
  db.py                 SQLite schema + all queries (built-in sqlite3) — shared by bot & GUI
  settings.py           default settings + settings spec (drives the GUI settings panel)
  strings.py            localized GUI-chrome strings, keyed by L1 (5.10)
  prompts.py            Prompt A + Prompt B builders (+ output schemas)
  llm/
    base.py             provider interface: prompt -> structured {message,vocab} / {summary,profile}
    claude.py           Claude provider (anthropic SDK, structured outputs, caching)
    openai.py           OpenAI provider (structured `parse`; SDK lazy-imported) — 5.24
    ollama.py           local provider via Ollama native /api/chat + schema constraint — 5.24
    factory.py          provider selection/construction from DB config (5.24)
  vocab.py              SRS scheduling
  memory.py             compaction (Tier 1 → Tier 2/3)
  conversation.py       the core pipeline (global lock → assemble → LLM → parse → store)
  scheduler.py          the proactive "clock" seam (present, not run in v1)
  onboarding.py         onboarding logic (driven by the GUI) + kickoff
  burst.py              inbound burst coalescing: per-chat debounce + serialized flush (5.17)
  handlers.py           Telegram handlers: guards + hand off to the burst buffer (NO commands)
gui/
  app.py                GUI server + native window (NiceGUI / FastAPI+HTMX + pywebview)
  views/                onboarding, settings, conversation (Correct/Translate), vocab, profile, summaries
```

The bot token lives in a local, gitignored `.env`; provider API keys are entered in
the GUI and stored in the SQLite DB (5.24), with `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`
in `.env` honored as a fallback. The SQLite file lives next to the app. No
encryption-at-rest in v1 (personal machine).

---

## 10. Build order (v1)

Tracer bullet first, then layer — get a talking bot fastest, de-risk the core, then
grow the GUI alongside each data feature:

1. **Thin end-to-end chat loop:** Telegram message → Claude replies in the target
   language at a hardcoded level → sent back (hardcoded persona, no DB, no GUI). The
   output schema is already `messages: string[]`, sent as a single bubble for now.
2. **SQLite + working buffer** (Tier 1 persistence).
3. **GUI shell + onboarding + settings:** the native window, first-run wizard, and
   settings panel; persona/language/level become GUI-configurable; kickoff greeting
   fires on completion.
4. **Vocab SRS + GUI vocab view** (structured `vocab` extraction, scheduling,
   reintroduction; review/curation in the GUI).
5. **Tiered memory / compaction + GUI profile & summaries views** (Tier 2 + Tier 3,
   Prompt B; profile curation in the GUI).
6. **GUI Correct/Translate actions + comprehensible-input polish + multi-bubble
   burst replies** (conversation view buttons; glosses; typing indicators +
   length-proportional delays; see 5.22).
7. **Ping seams** verified (schema/path present; clock still not run).

"v1 done" = steps 1–6 working, step 7's seams in place.

---

## 11. Open / future
- **Which L1s** ship with localized GUI chrome beyond English in v1.
- **Tunable defaults** to settle in testing: buffer size, summaries kept,
  due-vocab injection count, profile fact cap, effort levels.
- **Always-on migration** → split GUI (laptop) from bot (always-on box) into
  separate processes over `db.py`'s seam, and activate the proactive-ping clock
  (5.4/5.20).
- **Local-LLM backend** behind the provider interface (5.8).
- Cross-platform GUI packaging (Windows/Linux) beyond the macOS testing target.
- Voice messages (STT/TTS) — phase 2.
- **Far-future scaling only (not a v1 concern):** webhooks + always-on host,
  aiosqlite / Postgres, Redis / keyed locks — only if this ever goes multi-tenant.
