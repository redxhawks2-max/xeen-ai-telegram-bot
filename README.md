# ✨ Xeen AI — Telegram AI Bot

**Your personal AI workspace inside Telegram.** A production-ready, self-hosted
Telegram bot powered by **Google Gemini** and **MiMo (via NaraRouter)**.

Built with Python, `python-telegram-bot`, SQLite and Flask — deployable on the
**Render Free Web Service** plan, and easy to run locally or on Termux.

---

## Table of contents

1. [What Xeen AI is](#1-what-xeen-ai-is)
2. [Features](#2-features)
3. [Project structure](#3-project-structure)
4. [Install locally](#4-install-locally)
5. [Create your Telegram bot (BotFather)](#5-create-your-telegram-bot-botfather)
6. [Get a Gemini API key (Google AI Studio)](#6-get-a-gemini-api-key-google-ai-studio)
7. [How the NaraRouter MiMo API works](#7-how-the-nararouter-mimo-api-works)
8. [Where to put your API keys](#8-where-to-put-your-api-keys)
9. [Run locally](#9-run-locally)
10. [Deploy on Render (Free Web Service)](#10-deploy-on-render-free-web-service)
11. [Render Build & Start commands](#11-render-build--start-commands)
12. [Environment variables](#12-environment-variables)
13. [Run the test suite](#13-run-the-test-suite)
14. [Live provider self-check](#14-live-provider-self-check)
15. [Troubleshooting](#15-troubleshooting)
16. [Security warnings](#16-security-warnings)
17. [Termux (Android)](#17-termux-android)

---

## 1. What Xeen AI is

Xeen AI is a Telegram chatbot that brings two AI engines into one clean,
button-driven interface:

| Engine | What it is | Used for |
|---|---|---|
| ✨ **Gemini** | Google's multimodal model (`google-genai` SDK) | Chat, **images**, **voice notes** |
| 🧠 **MiMo** | Reasoning model served through **NaraRouter** (OpenAI-compatible) | Fast text chat |

You can switch engines at any time with the 🧠 **Model** button. The bot keeps
per-user conversation memory (SQLite), applies **personas**, transcribes voice
notes, understands photos, and never exposes a single secret.

---

## 2. Features

- 💬 **Natural conversations** with per-user memory (last `MAX_HISTORY` messages)
- 🧠 **Two AI engines** — ✨ Gemini and 🧠 MiMo, switchable from a menu
- 🎭 **5 personas** — General 🤖, Coder 💻, Writer ✍️, Teacher 📚, Creator 🎬
- 🖼️ **Image understanding** — send a photo, get an analysis (Gemini)
- 🎙️ **Voice transcription** — voice note → transcript → AI answer
- 🎛️ **Beautiful inline menu** — New Chat, Model, Persona, Capabilities,
  Settings, About (callback buttons, no typing needed)
- ⏳ **Rate limiting** per user (`RATE_LIMIT_SECONDS`)
- 🛡️ **Admin panel** (`/admin`) — total users & AI request stats
- 🧩 **Long-response splitting** — safe Telegram-HTML formatting, no crashes
- 🛡️ **Error-proof** — graceful failures, sanitized logs, no leaked secrets
- ⚙️ **Fully configurable** via environment variables — no code edits needed
  to change models

---

## 3. Project structure

```
xeen-ai-telegram-bot/
│
├── bot.py            # Telegram bot + Flask health server (entry point)
├── ai.py             # Gemini + MiMo providers, personas
├── database.py       # SQLite: users, memory, usage, prefs
├── formatting.py     # Safe Telegram-HTML formatting & message splitting
├── config.py         # Environment-variable loading & validation
├── self_check.py     # Optional: live provider test with real keys
├── requirements.txt  # Pinned dependencies
├── .env.example      # Copy to .env and fill in
├── .gitignore        # Protects secrets & databases
├── render.yaml       # Render Blueprint (Web Service, free plan)
├── start.sh          # Local / Termux launcher
├── README.md         # This file
└── tests/
    └── test_xeen.py  # Automated test suite (no API keys needed)
```

---

## 4. Install locally

Requires **Python 3.9+** (3.11+ recommended; tested on 3.13).

```bash
# 1. Clone / download the project and enter the folder
cd xeen-ai-telegram-bot

# 2. (Recommended) create a virtual environment
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create your .env file from the template
cp .env.example .env

# 5. Open .env and fill in your keys (sections 5–7 explain how to get them)

# 6. Run the bot
python bot.py
```

---

## 5. Create your Telegram bot (BotFather)

1. Open Telegram and search for **@BotFather** (the official bot).
2. Send `/newbot`.
3. Choose a display name, e.g. `Xeen AI`.
4. Choose a username, e.g. `xeen_ai_bot` (must end in `bot`).
5. BotFather replies with a **token** that looks like:
   `123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`
6. Put that token in `.env`:
   ```
   TELEGRAM_BOT_TOKEN=123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
   ```

> 🔒 The token is a password. Anyone with it can control your bot. Keep it
> secret — it must **never** be committed to GitHub.

---

## 6. Get a Gemini API key (Google AI Studio)

1. Go to <https://aistudio.google.com/apikey> (free Google account required).
2. Click **Create API key** and copy it (looks like `AIza...`).
3. Look at the **model ID** available in your account. In AI Studio you will
   see models such as `gemini-2.5-flash` or `gemini-2.0-flash`.
4. Put both in `.env`:
   ```
   GEMINI_API_KEY=AIza...
   GEMINI_MODEL=gemini-2.5-flash
   ```
   > The model ID is **not hardcoded** in this project — change
   > `GEMINI_MODEL` anytime without touching any code. If you leave it empty,
   > the bot falls back to `gemini-2.5-flash`.

---

## 7. How the NaraRouter MiMo API works

MiMo is served through **NaraRouter**, which exposes an **OpenAI-compatible**
API. That means we can use the standard `openai` Python SDK — we just point it
at NaraRouter's base URL.

```
MIMO_BASE_URL=https://router.bynara.id/v1
```

The OpenAI SDK then appends `/chat/completions` automatically, so the actual
endpoint that gets called is:

```
https://router.bynara.id/v1/chat/completions
```

**Important rules (also enforced by the config validator):**

- The OpenAI client receives exactly `https://router.bynara.id/v1`
  as its `base_url` — **never** append `/chat/completions` to `MIMO_BASE_URL`.
- Get your `MIMO_API_KEY` from the NaraRouter dashboard.
- Set your MiMo model with `MIMO_MODEL` (for example `mimo-v2.5-pro`).
  The default is only a fallback — change it in `.env` whenever needed.

```
MIMO_API_KEY=sk-...
MIMO_BASE_URL=https://router.bynara.id/v1
MIMO_MODEL=mimo-v2.5-pro
```

> 💡 Image analysis and voice transcription always use **Gemini** (the
> multimodal provider). If MiMo is selected and you send a photo, the bot
> says so politely instead of pretending MiMo did it.

---

## 8. Where to put your API keys

Everything sensitive is read from **environment variables** — never from code.

**Locally / Termux:** copy `.env.example` to `.env` and fill it in. The bot
loads it automatically (via `python-dotenv`). `.env` is in `.gitignore`, so it
can never be committed.

**On Render:** add the same variables in the dashboard
(**Environment → Add Environment Variable**). No `.env` file needed there.

---

## 9. Run locally

```bash
python bot.py
# or
./start.sh          # checks that .env exists, then starts the bot
```

You should see:

```
INFO xeen: Health server listening on http://0.0.0.0:10000
INFO xeen: ✨ Xeen AI starting — polling Telegram…
INFO xeen: Startup self-check ✅ gemini is reachable ...
```

Then open Telegram, find your bot, and send `/start`. 🎉

Optional: verify your live providers before deploying:

```bash
python self_check.py
```

---

## 10. Deploy on Render (Free Web Service)

> This project is designed for the **free** Render **Web Service** — **not** a
> Background Worker. A tiny Flask health server runs inside the same process
> so Render sees a live HTTP endpoint; the bot polls Telegram in the main
> process.

### Option A — Render Blueprint (easiest, recommended)

1. Push this repository to **GitHub**.
2. In Render: **New → Blueprint**, select the repo.
3. Render reads `render.yaml` and creates the service. The secret variables
   (`sync: false`) appear for you to fill in — add your real values.
4. Click **Deploy** (it may need a manual deploy the first time).

### Option B — Manual Web Service

1. In Render: **New → Web Service**, connect the GitHub repo.
2. Fill in:
   - **Runtime:** Python
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python bot.py`
   - **Instance Type:** Free
3. In **Environment**, add all variables from [section 12](#12-environment-variables).
4. **Deploy.** Render automatically sets `PORT`; the bot binds to it.

### Keeping the free instance awake

Render free services **sleep after ~15 minutes of no inbound traffic**.
Telegram polling is outbound, so it doesn't count. A free uptime monitor such
as **UptimeRobot** hitting `https://<your-service>.onrender.com/health` every
~10 minutes keeps it warm. (Sleeping is normal on the free tier anyway — the
bot wakes up within seconds of a user message.)

---

## 11. Render Build & Start commands

| Setting | Value |
|---|---|
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python bot.py` |
| Health Check Path | `/` |
| Service Type | Web Service (free) |

Health endpoints exposed by the bot:

- `GET /` → `Xeen AI Bot is running!`
- `GET /health` → `{"status": "ok", "service": "xeen-ai"}`

---

## 12. Environment variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | ✅ | — | Token from @BotFather |
| `GEMINI_API_KEY` | ✅ | — | Key from Google AI Studio |
| `GEMINI_MODEL` | no | `gemini-2.5-flash` | Exact Gemini model ID from your account |
| `MIMO_API_KEY` | ✅ | — | Key from NaraRouter |
| `MIMO_BASE_URL` | no | `https://router.bynara.id/v1` | Base URL only — no `/chat/completions` |
| `MIMO_MODEL` | no | `mimo-v2.5-pro` | MiMo model ID |
| `DEFAULT_MODEL` | no | `gemini` | Engine for new users: `gemini` or `mimo` |
| `MAX_HISTORY` | no | `20` | Recent messages sent to the AI per user |
| `RATE_LIMIT_SECONDS` | no | `1.5` | Min. seconds between a user's messages |
| `ADMIN_ID` | no | empty | Numeric Telegram ID allowed to use `/admin` |
| `PORT` | no | `10000` | Health server port (Render sets this) |
| `DB_PATH` | no | `memory.db` | SQLite database file |

---

## 13. Run the test suite

The automated tests verify everything that can be verified **without real API
keys**: config loading, the NaraRouter base URL, SQLite, HTML formatting,
long-message splitting, the health endpoints, Telegram handlers, callbacks,
model/persona switching, rate limiting and secret sanitization.

```bash
python -m unittest discover -s tests -v
```

Run syntax checks:

```bash
python -m py_compile bot.py ai.py database.py formatting.py config.py
```

> ⚠️ The tests use fake keys and mocked network calls. They prove the code is
> wired correctly, **not** that your real keys work — run `python self_check.py`
> for that.

---

## 14. Live provider self-check

With your real keys in place:

```bash
python self_check.py
```

Expected output:

```
✨ Testing Gemini (model: gemini-2.5-flash) …
   ✅ OK — reply: 'OK'
🧠 Testing MiMo via NaraRouter (base: https://router.bynara.id/v1, model: mimo-v2.5-pro) …
   ✅ OK — reply: 'OK'
```

If either line shows ❌, check the corresponding key/model in `.env`.

---

## 15. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `❌ Xeen AI cannot start — configuration problems` | A required variable is missing. The log names it; add it to `.env` or Render env. |
| Bot replies `⚠️ The Gemini request failed…` | `GEMINI_MODEL` isn't a valid model ID for your key, or `GEMINI_API_KEY` is wrong. Run `python self_check.py`. |
| Bot replies `⚠️ The MiMo request failed…` | Check `MIMO_API_KEY`, `MIMO_BASE_URL` (must be `https://router.bynara.id/v1`, no suffix) and `MIMO_MODEL`. |
| Bot doesn't respond at all | Token wrong/revoked; restart the bot from @BotFather (`/revoke` recreates the token). Check the logs. |
| `/admin` says access denied | `ADMIN_ID` must be your exact numeric ID (get it with `/id`). |
| Voice note fails | The format is unsupported or Gemini is busy. Try again; other formats (ogg/mp3/wav/m4a) work. |
| Long messages get cut weirdly | The bot splits at ~3900 chars — this is intentional and safe. |
| Render service shows "sleeping" | Normal on free tier. Use UptimeRobot against `/health` to keep it warm. |
| `MemoryError`/disk issues on Render | Free instances have an ephemeral disk — `memory.db` resets on redeploy. Expected on free tier. |
| Port already in use | Set `PORT` to another value, or kill the process using it. |

---

## 16. Security warnings

- 🔒 **Never commit `.env`.** It's git-ignored, but double-check before pushing.
- 🔒 **Never paste your token or API keys** into GitHub issues, screenshots or
  chat messages. If a secret leaks, rotate it (BotFather `/revoke`; regenerate
  the AI keys).
- 🔒 The bot **sanitizes logs**: any exception containing a token, API key or
  authorization header is redacted before it is written.
- 🔒 SQLite stores **no secrets** — only user IDs, messages, and usage counts.
- 🔒 All database access uses **parameterized queries** (no SQL injection).
- 🔒 Only the configured `ADMIN_ID` can see `/admin` statistics.
- 🔒 Per-user rate limiting protects your API quota from accidental spam.
- ⚠️ Telegram bots are public: anyone with your bot's username can talk to it.
  Treat the data it stores accordingly. For private use, don't share the bot's
  username publicly.

---

## 17. Termux (Android)

Termux-friendly: no Docker, no heavy system dependencies.

```bash
pkg update && pkg install python git
git clone <your-repo-url> && cd xeen-ai-telegram-bot
pip install -r requirements.txt
cp .env.example .env        # edit with your keys (nano .env)
./start.sh
```

Keep the Termux session open (or use `tmux`) while you want the bot running.
Make sure `ADMIN_ID` is set to your numeric ID so only you can use `/admin`.

---

## License

Free to use, modify and self-host. No warranty — use at your own risk.
