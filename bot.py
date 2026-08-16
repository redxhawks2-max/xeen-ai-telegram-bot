#!/usr/bin/env python3
"""
✨ Xeen AI — your personal AI workspace inside Telegram.

Entry point:  python bot.py
(Requires the environment variables listed in .env.example)

Architecture
------------
* A Flask health server runs in a background thread so the app satisfies
  Render's "Web Service" HTTP requirement (it must listen on $PORT).
* The Telegram bot (python-telegram-bot) polls Telegram in the main process
  and is never blocked by the health server.
* AI calls are wrapped in asyncio.to_thread so a slow provider response
  never blocks the event loop.
"""

import asyncio
import html
import logging
import re
import threading
import time

from flask import Flask, jsonify
from telegram import (InlineKeyboardButton, InlineKeyboardMarkup, Update)
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

import ai
import config
from database import Database
from formatting import format_response, split_into_chunks, strip_tags

# ---------------------------------------------------------------------------
# Logging (sanitized — tokens/keys never reach the logs)
# ---------------------------------------------------------------------------

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
# The Telegram/httpx loggers can echo raw request URLs; keep them quiet and
# rely on our own sanitized logging instead.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.INFO)
logging.getLogger("werkzeug").setLevel(logging.WARNING)

logger = logging.getLogger("xeen")

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

db = Database(config.DB_PATH)
provider = ai.AI()

# Per-user rate limiting (in-memory; resets on restart, which is fine).
_last_msg: dict = {}
_last_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Secret sanitizer — never leak tokens/keys into logs or errors
# ---------------------------------------------------------------------------

_SECRETS = [config.TELEGRAM_BOT_TOKEN, config.GEMINI_API_KEY,
            config.MIMO_API_KEY]


def sanitize(text) -> str:
    """Redact every known secret and common secret-like patterns."""
    out = str(text)
    for secret in _SECRETS:
        if secret:
            out = out.replace(secret, "[REDACTED]")
    # Telegram bot token shape: 8-10 digits : long alphanumeric string
    out = re.sub(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b", "[REDACTED_TOKEN]", out)
    # Authorization / key=value patterns
    out = re.sub(r"(?i)\b(api[_-]?key|authorization|token)\b[=:\s]+\S+",
                 r"\1=[REDACTED]", out)
    return out


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

def _rate_allowed(user_id: int) -> bool:
    """True if the user may send another message now. Admin is exempt."""
    if config.ADMIN_ID and str(user_id) == config.ADMIN_ID:
        return True
    now = time.time()
    with _last_lock:
        last = _last_msg.get(user_id, 0.0)
        if now - last < config.RATE_LIMIT_SECONDS:
            return False
        _last_msg[user_id] = now
    return True


# ---------------------------------------------------------------------------
# Inline keyboards (UI)
# ---------------------------------------------------------------------------

def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text, callback_data=data)


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("✨ New Chat", "new:confirm"), _btn("🧠 Model", "model:show")],
        [_btn("🎭 Persona", "persona:show"),
         _btn("💡 Capabilities", "capabilities")],
        [_btn("⚙️ Settings", "settings"), _btn("❤️ About", "about")],
    ])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_btn("↩️ Back", "menu:main")]])


def model_keyboard(user_id: int) -> InlineKeyboardMarkup:
    current = db.get_pref(user_id, "model", config.DEFAULT_MODEL)
    gemini_label = "✨ Gemini ✅" if current == "gemini" else "✨ Gemini"
    mimo_label = "🧠 MiMo ✅" if current == "mimo" else "🧠 MiMo"
    return InlineKeyboardMarkup([
        [_btn(gemini_label, "model:gemini"), _btn(mimo_label, "model:mimo")],
        [_btn("↩️ Back", "menu:main")],
    ])


def persona_keyboard(user_id: int) -> InlineKeyboardMarkup:
    current = db.get_pref(user_id, "persona", ai.DEFAULT_PERSONA)
    rows = []
    for key, persona in ai.PERSONAS.items():
        label = persona["label"]
        if key == current:
            label += " ✅"
        rows.append([_btn(label, f"persona:{key}")])
    rows.append([_btn("↩️ Back", "menu:main")])
    return InlineKeyboardMarkup(rows)


def confirm_new_chat_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🗑️ Yes, clear it", "new:yes"),
         _btn("Cancel", "new:no")],
    ])


def settings_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🧠 Model", "model:show"), _btn("🎭 Persona", "persona:show")],
        [_btn("🗑️ Clear memory", "new:confirm")],
        [_btn("↩️ Back", "menu:main")],
    ])


# ---------------------------------------------------------------------------
# Static texts
# ---------------------------------------------------------------------------

WELCOME = (
    "✨ <b>Xeen AI</b>\n"
    "\n"
    "Your personal AI workspace inside Telegram.\n"
    "\n"
    "💬 Natural conversations\n"
    "🧠 Deep reasoning\n"
    "💻 Coding & debugging\n"
    "✍️ Writing & scripts\n"
    "🎬 Content creation\n"
    "📚 Study help\n"
    "🖼️ Image understanding\n"
    "🎙️ Voice transcription\n"
    "\n"
    "Just send a message, a photo or a voice note to begin. 👇"
)

HELP = (
    "✨ <b>Xeen AI — Help</b>\n"
    "\n"
    "Send a message and I'll reply. You can also send photos 🖼️ or "
    "voice notes 🎙️.\n"
    "\n"
    "<b>Commands:</b>\n"
    "/start — welcome screen & main menu\n"
    "/help — this help\n"
    "/new — clear your conversation memory\n"
    "/model — switch AI model (✨ Gemini / 🧠 MiMo)\n"
    "/persona — choose a persona (🤖 💻 ✍️ 📚 🎬)\n"
    "/status — your current model, persona & memory size\n"
    "/id — show your Telegram user ID\n"
    "/admin — admin panel (admin only)\n"
    "\n"
    "Tip: use the buttons on the /start menu for everything."
)

CAPABILITIES = (
    "💡 <b>What Xeen AI can do</b>\n"
    "\n"
    "💬 <b>Conversations</b> — natural chat with memory (last "
    f"{config.MAX_HISTORY} messages).\n"
    "🧠 <b>Two AI engines</b> — switch between ✨ Gemini and 🧠 MiMo "
    "(via NaraRouter) anytime.\n"
    "🎭 <b>Personas</b> — General, Coder, Writer, Teacher, Creator.\n"
    "🖼️ <b>Images</b> — send a photo and ask anything about it.\n"
    "🎙️ <b>Voice</b> — send a voice note; you get a transcript + answer.\n"
    "⚙️ <b>Settings</b> — pick your model, persona and clear memory in one place.\n"
    "\n"
    "Use /new to start a fresh conversation whenever you like."
)

ABOUT = (
    "❤️ <b>About Xeen AI</b>\n"
    "\n"
    "Xeen AI is a personal AI workspace inside Telegram, powered by "
    "✨ Google Gemini and 🧠 MiMo via NaraRouter.\n"
    "\n"
    "🛠️ Built with Python, python-telegram-bot, SQLite and Flask.\n"
    "🔒 No API keys are ever shared with Telegram; secrets live only in "
    "your environment variables.\n"
    "\n"
    "Open source & self-hosted — deploy it anywhere."
)

SETTINGS = (
    "⚙️ <b>Settings</b>\n"
    "\n"
    "Choose what you want to adjust:"
)

MODEL_MENU = (
    "🧠 <b>Choose your AI model</b>\n"
    "\n"
    "✨ <b>Gemini</b> — Google's multimodal model (text, images, voice).\n"
    "🧠 <b>MiMo</b> — reasoning model served through NaraRouter.\n"
    "\n"
    "Images and voice notes are always processed by Gemini."
)

PERSONA_MENU = (
    "🎭 <b>Choose your persona</b>\n"
    "\n"
    "Each persona changes how I think and respond:"
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _esc(text) -> str:
    """Escape user-supplied text for Telegram HTML."""
    return html.escape(str(text or ""))


async def _current_model(user_id: int) -> str:
    return db.get_pref(user_id, "model", config.DEFAULT_MODEL)


def _model_label(model: str) -> str:
    return "✨ Gemini" if model == "gemini" else "🧠 MiMo"


def _model_id(model: str) -> str:
    return config.GEMINI_MODEL if model == "gemini" else config.MIMO_MODEL


async def _send_friendly_error(chat, message: str = None) -> None:
    text = message or ("⚠️ Something went wrong.\n"
                       "Please try again in a moment.")
    try:
        await chat.send_message(text)
    except Exception:  # noqa: BLE001 - never crash on a failed error message
        logger.error("Could not deliver error message to chat %s",
                     getattr(chat, "id", "?"))


async def _send_long(bot, chat_id: int, text: str,
                     reply_to_message_id: int = None) -> None:
    """
    Format + send a (possibly very long) AI response.

    Splits around 3900 characters, sends HTML first and falls back to
    plain text if Telegram rejects the HTML for any reason.
    """
    formatted = format_response(text)
    chunks = split_into_chunks(formatted)
    for index, chunk in enumerate(chunks):
        try:
            await bot.send_message(
                chat_id, chunk, parse_mode=ParseMode.HTML,
                reply_to_message_id=reply_to_message_id)
        except Exception:  # noqa: BLE001 - fall back to plain text
            try:
                await bot.send_message(
                    chat_id, strip_tags(chunk),
                    reply_to_message_id=reply_to_message_id)
            except Exception:  # noqa: BLE001 - give up quietly
                logger.error("Failed to deliver a response chunk to chat %s",
                             chat_id)
        if index < len(chunks) - 1:
            await asyncio.sleep(0.4)  # avoid Telegram flood limits


async def _register_user(user) -> None:
    db.upsert_user(user.id, user.username, user.first_name)


def _guess_audio_mime(file) -> str:
    """Best-effort MIME type for an audio file from Telegram."""
    if getattr(file, "mime_type", None):
        return file.mime_type
    name = (getattr(file, "file_name", "") or "").lower()
    mapping = {
        ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
        ".ogg": "audio/ogg", ".oga": "audio/ogg", ".aac": "audio/aac",
        ".flac": "audio/flac", ".opus": "audio/ogg",
    }
    for ext, mime in mapping.items():
        if name.endswith(ext):
            return mime
    return "audio/ogg"


# ---------------------------------------------------------------------------
# Core AI chat flow
# ---------------------------------------------------------------------------

async def _handle_chat(update: Update, context: ContextTypes.DEFAULT_TYPE,
                       user_text: str, reply_to_message_id: int = None) -> None:
    """The shared text->AI->reply pipeline used by text and voice messages."""
    user = update.effective_user
    chat = update.effective_chat

    db.save_message(user.id, "user", user_text)
    history = db.load_history(user.id, config.MAX_HISTORY)
    persona = db.get_pref(user.id, "persona", ai.DEFAULT_PERSONA)
    model = await _current_model(user.id)
    system_prompt = ai.persona_system_prompt(persona)

    try:
        answer = await asyncio.to_thread(
            provider.chat, model, system_prompt, history, user_text)
    except ai.AIError as exc:
        logger.warning("AI error for user %s: %s", user.id, sanitize(exc))
        await _send_friendly_error(chat, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - defensive
        logger.error("Unexpected AI failure for user %s: %s",
                     user.id, sanitize(exc))
        await _send_friendly_error(chat)
        return

    db.save_message(user.id, "assistant", answer)
    db.log_usage(user.id, model)
    await _send_long(context.bot, chat.id, answer, reply_to_message_id)


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)
    await update.message.reply_text(WELCOME,
                                    reply_markup=main_menu_keyboard(),
                                    parse_mode=ParseMode.HTML)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _register_user(update.effective_user)
    await update.message.reply_text(HELP, parse_mode=ParseMode.HTML)


async def cmd_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)
    db.clear_history(user.id)
    await update.message.reply_text(
        "🗑️ Conversation memory cleared.\n\n"
        "A fresh chat with Xeen AI is ready. ✨",
        reply_markup=main_menu_keyboard())


async def cmd_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)
    await update.message.reply_text(MODEL_MENU,
                                    reply_markup=model_keyboard(user.id),
                                    parse_mode=ParseMode.HTML)


async def cmd_persona(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)
    await update.message.reply_text(PERSONA_MENU,
                                    reply_markup=persona_keyboard(user.id),
                                    parse_mode=ParseMode.HTML)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)
    persona = db.get_pref(user.id, "persona", ai.DEFAULT_PERSONA)
    model = await _current_model(user.id)
    history = db.load_history(user.id, config.MAX_HISTORY)
    text = (
        "📊 <b>Your Status</b>\n\n"
        f"👤 Name: {_esc(user.first_name)}\n"
        f"🆔 ID: <code>{user.id}</code>\n"
        f"🧠 Model: {_model_label(model)} "
        f"(<code>{_esc(_model_id(model))}</code>)\n"
        f"🎭 Persona: {_esc(ai.persona_label(persona))}\n"
        f"🧠 Memory: {len(history)} message(s) in context\n"
        f"📦 History limit: {config.MAX_HISTORY}"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML,
                                    reply_markup=main_menu_keyboard())


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)
    await update.message.reply_text(
        f"🆔 Your Telegram numeric user ID:\n<code>{user.id}</code>",
        parse_mode=ParseMode.HTML)


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await _register_user(user)

    if not config.ADMIN_ID or str(user.id) != config.ADMIN_ID:
        await update.message.reply_text(
            "🛡️ Access denied. This command is only available to the "
            "configured admin.")
        return

    users = db.count_users()
    requests = db.count_usage()
    requests_today = db.count_usage_today()
    text = (
        "🛡️ <b>Xeen AI Admin</b>\n\n"
        f"👥 Total users: {users}\n"
        f"💬 AI requests (all time): {requests}\n"
        f"📅 AI requests today: {requests_today}\n"
        f"🧠 Model (Gemini): <code>{_esc(config.GEMINI_MODEL)}</code>\n"
        f"🧠 Model (MiMo): <code>{_esc(config.MIMO_MODEL)}</code>"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


# ---------------------------------------------------------------------------
# Callback queries (menu buttons)
# ---------------------------------------------------------------------------

async def on_callback(update: Update,
                      context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    data = query.data or ""
    chat = query.message.chat if query.message else update.effective_chat

    async def show(text: str, keyboard) -> None:
        """Edit the menu message in place; fall back to a new message."""
        try:
            await query.edit_message_text(text, reply_markup=keyboard,
                                          parse_mode=ParseMode.HTML)
        except Exception:  # noqa: BLE001 - message may be too old to edit
            try:
                await chat.send_message(text, reply_markup=keyboard,
                                        parse_mode=ParseMode.HTML)
            except Exception:  # noqa: BLE001 - last resort
                logger.error("Callback UI failed for user %s", user.id)

    if data == "menu:main":
        await show(WELCOME, main_menu_keyboard())

    elif data == "new:confirm":
        await show("🗑️ Clear your conversation memory?\n\n"
                   "This cannot be undone.",
                   confirm_new_chat_keyboard())

    elif data == "new:yes":
        db.clear_history(user.id)
        await show("🗑️ Memory cleared. A fresh chat is ready. ✨",
                   main_menu_keyboard())

    elif data == "new:no":
        await show(WELCOME, main_menu_keyboard())

    elif data == "model:show":
        await show(MODEL_MENU, model_keyboard(user.id))

    elif data in ("model:gemini", "model:mimo"):
        model = data.split(":")[1]
        db.set_pref(user.id, "model", model)
        await show(
            f"✅ Model set to {_model_label(model)}.\n\n"
            f"Current model ID: <code>{_esc(_model_id(model))}</code>\n"
            "Just send a message to use it.",
            model_keyboard(user.id))

    elif data == "persona:show":
        await show(PERSONA_MENU, persona_keyboard(user.id))

    elif data.startswith("persona:"):
        key = data.split(":", 1)[1]
        if key in ai.PERSONAS:
            db.set_pref(user.id, "persona", key)
            await show(
                f"✅ Persona set to {ai.persona_label(key)}.\n\n"
                "I'll adapt my responses to this persona from now on.",
                persona_keyboard(user.id))

    elif data == "capabilities":
        await show(CAPABILITIES, back_keyboard())

    elif data == "settings":
        await show(SETTINGS, settings_keyboard())

    elif data == "about":
        await show(ABOUT, back_keyboard())


# ---------------------------------------------------------------------------
# Message handlers
# ---------------------------------------------------------------------------

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    text = (update.message.text or "").strip()

    if not text:
        await chat.send_message("🤔 I couldn't read that message. "
                                "Please try again.")
        return
    if not _rate_allowed(user.id):
        await chat.send_message(
            "⏳ Please slow down a little — you're sending messages too "
            "quickly.",
            reply_to_message_id=update.message.message_id)
        return

    await _register_user(user)
    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)
    await _handle_chat(update, context, text,
                       reply_to_message_id=update.message.message_id)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat

    if not _rate_allowed(user.id):
        await chat.send_message(
            "⏳ Please slow down a little — you're sending messages too "
            "quickly.",
            reply_to_message_id=update.message.message_id)
        return

    await _register_user(user)
    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)

    caption = (update.message.caption or "").strip()
    prompt = caption or "Describe this image in detail."
    model = await _current_model(user.id)

    note = ("🖼️ Image analysis is powered by ✨ Gemini "
            "(MiMo doesn't process images here). Analyzing…"
            if model == "mimo" else "🖼️ Analyzing your image…")
    await chat.send_message(note, reply_to_message_id=update.message.message_id)

    try:
        photo = update.message.photo[-1]  # largest available size
        file = await context.bot.get_file(photo.file_id)
        image_bytes = bytes(await file.download_as_bytearray())
        result = await asyncio.to_thread(
            provider.analyze_image, image_bytes, "image/jpeg", prompt)
    except ai.AIError as exc:
        await _send_friendly_error(chat, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - defensive
        logger.error("Photo download/analysis failed for user %s: %s",
                     user.id, sanitize(exc))
        await _send_friendly_error(chat)
        return

    db.save_message(user.id, "user", f"[🖼️ Image] {prompt}")
    db.save_message(user.id, "assistant", result)
    db.log_usage(user.id, "gemini")

    await chat.send_message("🖼️ <b>Image Analysis</b>",
                            parse_mode=ParseMode.HTML,
                            reply_to_message_id=update.message.message_id)
    await _send_long(context.bot, chat.id, result)


async def on_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat

    if not _rate_allowed(user.id):
        await chat.send_message(
            "⏳ Please slow down a little — you're sending messages too "
            "quickly.",
            reply_to_message_id=update.message.message_id)
        return

    await _register_user(user)
    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)

    media = update.message.voice or update.message.audio
    if media is None:
        await chat.send_message("🎙️ I couldn't read that voice message.")
        return

    await chat.send_message("🎙️ Transcribing your voice note…")

    try:
        file = await context.bot.get_file(media.file_id)
        audio_bytes = bytes(await file.download_as_bytearray())
        mime = _guess_audio_mime(file)
        transcript = await asyncio.to_thread(
            provider.transcribe_audio, audio_bytes, mime)
    except ai.AIError as exc:
        await _send_friendly_error(chat, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - defensive
        logger.error("Voice download/transcription failed for user %s: %s",
                     user.id, sanitize(exc))
        await _send_friendly_error(chat)
        return

    await chat.send_message("🎙️ <b>Transcript</b>",
                            parse_mode=ParseMode.HTML,
                            reply_to_message_id=update.message.message_id)
    await _send_long(context.bot, chat.id, transcript)

    # Send the transcript to the selected AI for an answer.
    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)
    await _handle_chat(update, context, transcript)


async def on_other(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Stickers, documents, locations, etc. — friendly pointer to features."""
    await update.effective_chat.send_message(
        "📎 I can handle text messages, photos 🖼️ and voice notes 🎙️.\n"
        "Try sending one of those!")


# ---------------------------------------------------------------------------
# Global error handler (never crashes the bot, logs are sanitized)
# ---------------------------------------------------------------------------

async def error_handler(update: object,
                        context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Unhandled update error: %s", sanitize(context.error))
    try:
        if update is not None and hasattr(update, "effective_chat") \
                and update.effective_chat is not None:
            await update.effective_chat.send_message(
                "⚠️ Something went wrong.\nPlease try again in a moment.")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# HTTP health server (Render Web Service requirement)
# ---------------------------------------------------------------------------

def _create_flask_app() -> Flask:
    app = Flask("xeen-health")

    @app.get("/")
    def home():
        return "Xeen AI Bot is running!"

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "xeen-ai"})

    return app


def _start_health_server() -> None:
    app = _create_flask_app()
    host, port = "0.0.0.0", config.PORT
    logger.info("Health server listening on http://%s:%d", host, port)
    # A tiny embedded server is fine: this endpoint exists so Render can see
    # the process is alive. Telegram polling runs in the main thread.
    app.run(host=host, port=port, debug=False,
            use_reloader=False, threaded=True)


def _start_health_thread() -> threading.Thread:
    thread = threading.Thread(target=_start_health_server,
                              name="xeen-health", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# Startup provider self-check (non-fatal, runs in background)
# ---------------------------------------------------------------------------

def _run_self_check() -> None:
    """Ping both providers once at startup and log the outcome."""
    for name in ("gemini", "mimo"):
        try:
            result = provider.ping(name)
            logger.info("Startup self-check ✅ %s is reachable "
                        "(model '%s', reply: %r)",
                        name, _model_id(name), result[:30])
        except Exception as exc:  # noqa: BLE001 - non-fatal
            logger.warning(
                "Startup self-check ⚠️ %s is NOT reachable: %s. "
                "Check your %s_API_KEY and %s_MODEL. The bot will keep "
                "running and errors will be shown to users.",
                name, sanitize(exc), name.upper(), name.upper())


# ---------------------------------------------------------------------------
# Application assembly
# ---------------------------------------------------------------------------

def build_application() -> Application:
    application = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("new", cmd_new))
    application.add_handler(CommandHandler("model", cmd_model))
    application.add_handler(CommandHandler("persona", cmd_persona))
    application.add_handler(CommandHandler("status", cmd_status))
    application.add_handler(CommandHandler("id", cmd_id))
    application.add_handler(CommandHandler("admin", cmd_admin))

    application.add_handler(CallbackQueryHandler(on_callback))

    application.add_handler(MessageHandler(filters.PHOTO, on_photo))
    application.add_handler(MessageHandler(
        filters.VOICE | filters.AUDIO, on_voice))
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, on_text))
    application.add_handler(MessageHandler(~filters.TEXT, on_other))

    application.add_error_handler(error_handler)
    return application


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    problems = config.validate()
    if problems:
        logger.error("❌ Xeen AI cannot start — configuration problems:")
        for problem in problems:
            logger.error("   • %s", problem)
        logger.error(
            "👉 Set the missing environment variables (see .env.example or "
            "the Render dashboard) and restart.")
        raise SystemExit(1)

    _start_health_thread()

    application = build_application()

    threading.Thread(target=_run_self_check, daemon=True,
                     name="provider-self-check").start()

    logger.info("✨ Xeen AI starting — polling Telegram…")
    application.run_polling(allowed_updates=Update.ALL_TYPES,
                            drop_pending_updates=True)


if __name__ == "__main__":
    main()
