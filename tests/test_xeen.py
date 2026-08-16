"""
Xeen AI — automated test suite (standard library only).

Run from the project root:

    python -m unittest discover -s tests -v

What is verified without real API keys:
    * environment-variable loading & validation
    * SQLite database (users / memory / usage / prefs)
    * safe Telegram-HTML formatting + long-message splitting
    * AI client wiring (NaraRouter base_url, Gemini content shapes)
    * HTTP health endpoints (Flask test client + real socket thread)
    * Telegram handlers, callback routing, model/persona switching
    * rate limiting & admin checks
    * secret sanitization

Live provider calls (Gemini / MiMo) need real keys — run self_check.py.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

# ---------------------------------------------------------------------------
# Environment FIRST — the modules read env vars at import time.
# ---------------------------------------------------------------------------

_TEST_DIR = tempfile.mkdtemp(prefix="xeen_test_")

os.environ["TELEGRAM_BOT_TOKEN"] = "123456789:TESTTOKEN_abcdefghijklmnopqrstuvwxyz1234567890"
os.environ["GEMINI_API_KEY"] = "AIza-synthetictestkey-12345"
os.environ["GEMINI_MODEL"] = "gemini-test-model"
os.environ["MIMO_API_KEY"] = "sk-synthetictestkey-12345"
os.environ["MIMO_BASE_URL"] = "https://router.bynara.id/v1"
os.environ["MIMO_MODEL"] = "mimo-test-model"
os.environ["DEFAULT_MODEL"] = "gemini"
os.environ["MAX_HISTORY"] = "20"
os.environ["RATE_LIMIT_SECONDS"] = "1.5"
os.environ["ADMIN_ID"] = "111222333"
os.environ["PORT"] = "10000"
os.environ["DB_PATH"] = os.path.join(_TEST_DIR, "memory.db")

import ai                                # noqa: E402
import bot                               # noqa: E402
import config                            # noqa: E402
import database                          # noqa: E402
import formatting                        # noqa: E402

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class FakeUser:
    def __init__(self, user_id, username="testuser", first_name="Test"):
        self.id = user_id
        self.username = username
        self.first_name = first_name


class FakeChat:
    def __init__(self, chat_id):
        self.id = chat_id
        self.sent = []

    async def send_message(self, text, **kwargs):
        self.sent.append((text, kwargs))
        return object()


class FakeMessage:
    def __init__(self, chat, text=None, message_id=1, photo=None,
                 voice=None, audio=None, caption=None):
        self.chat = chat
        self.text = text
        self.message_id = message_id
        self.photo = photo
        self.voice = voice
        self.audio = audio
        self.caption = caption
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs))
        return object()


class FakeCallbackQuery:
    def __init__(self, data, user, chat):
        self.data = data
        self.from_user = user
        self.message = SimpleNamespace(chat=chat)
        self.answered = False
        self.edits = []

    async def answer(self):
        self.answered = True

    async def edit_message_text(self, text, **kwargs):
        self.edits.append((text, kwargs))
        return object()


class FakeUpdate:
    def __init__(self, message=None, callback_query=None, user=None,
                 chat=None):
        self.message = message
        self.callback_query = callback_query
        self.effective_user = user
        self.effective_chat = chat


class FakeFile:
    def __init__(self, file_id, data=b"fake-audio-bytes"):
        self.file_id = file_id
        self._data = data
        self.mime_type = "audio/ogg"
        self.file_name = "note.ogg"

    async def download_as_bytearray(self):
        return bytearray(self._data)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.actions = []

    async def send_chat_action(self, chat_id, action):
        self.actions.append((chat_id, action))

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return object()

    async def get_file(self, file_id):
        return FakeFile(file_id)


class FakeContext:
    def __init__(self, fbot=None):
        self.bot = fbot or FakeBot()


class FakeProvider:
    """Replaces bot.provider for pipeline tests (no network)."""

    def __init__(self):
        self.calls = []

    def chat(self, provider, system_prompt, history, user_text):
        self.calls.append(("chat", provider, system_prompt, history, user_text))
        return f"Hello **world** from {provider}!"

    def analyze_image(self, image_bytes, mime_type, prompt):
        self.calls.append(("image", mime_type, prompt))
        return "This image shows a cat on a laptop."

    def transcribe_audio(self, audio_bytes, mime_type):
        self.calls.append(("audio", mime_type))
        return "This is a test transcript."

    def ping(self, provider):
        return "OK"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

class TestConfig(unittest.TestCase):

    def test_loaded_from_env(self):
        self.assertEqual(config.TELEGRAM_BOT_TOKEN,
                         os.environ["TELEGRAM_BOT_TOKEN"])
        self.assertEqual(config.GEMINI_API_KEY, os.environ["GEMINI_API_KEY"])
        self.assertEqual(config.MIMO_API_KEY, os.environ["MIMO_API_KEY"])
        self.assertEqual(config.GEMINI_MODEL, "gemini-test-model")
        self.assertEqual(config.MIMO_MODEL, "mimo-test-model")

    def test_nararouter_base_url_exact(self):
        # The OpenAI client must receive exactly the base URL — never with
        # "/chat/completions" appended.
        self.assertEqual(config.MIMO_BASE_URL, "https://router.bynara.id/v1")
        self.assertFalse(config.MIMO_BASE_URL.endswith("/chat/completions"))

    def test_validate_ok_with_env_set(self):
        self.assertEqual(config.validate(), [])

    def test_validate_flags_missing_token(self):
        env = dict(os.environ)
        env.pop("TELEGRAM_BOT_TOKEN", None)
        code = "import config; print('|'.join(config.validate()))"
        result = subprocess.run(
            [sys.executable, "-c", code], env=env,
            capture_output=True, text=True, cwd=PROJECT_ROOT, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("TELEGRAM_BOT_TOKEN", result.stdout)

    def test_validate_flags_chat_completions_in_base_url(self):
        env = dict(os.environ)
        env["MIMO_BASE_URL"] = "https://router.bynara.id/v1/chat/completions"
        code = "import config; print('|'.join(config.validate()))"
        result = subprocess.run(
            [sys.executable, "-c", code], env=env,
            capture_output=True, text=True, cwd=PROJECT_ROOT, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("/chat/completions", result.stdout)

    def test_defaults_fallback_when_empty(self):
        env = dict(os.environ)
        env["GEMINI_MODEL"] = ""
        env["MIMO_MODEL"] = ""
        code = ("import config; "
                "print(config.GEMINI_MODEL, config.MIMO_MODEL)")
        result = subprocess.run(
            [sys.executable, "-c", code], env=env,
            capture_output=True, text=True, cwd=PROJECT_ROOT, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("gemini-2.5-flash", result.stdout)
        self.assertIn("mimo-v2.5-pro", result.stdout)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

class TestDatabase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.db = database.Database(os.path.join(_TEST_DIR, "test_database.db"))

    def setUp(self):
        self.uid = 900001
        self.db.clear_history(self.uid)

    def test_upsert_and_count_users(self):
        before = self.db.count_users()
        self.db.upsert_user(self.uid, "alice", "Alice")
        after = self.db.count_users()
        self.assertEqual(after, before + 1)
        # upsert again must not create a duplicate
        self.db.upsert_user(self.uid, "alice2", "Alice2")
        self.assertEqual(self.db.count_users(), after)

    def test_save_load_clear_history(self):
        self.db.save_message(self.uid, "user", "hi")
        self.db.save_message(self.uid, "assistant", "hello")
        history = self.db.load_history(self.uid, 100)
        self.assertEqual(history, [("user", "hi"), ("assistant", "hello")])
        self.assertEqual(self.db.memory_size(self.uid), 2)
        self.db.clear_history(self.uid)
        self.assertEqual(self.db.load_history(self.uid, 100), [])
        self.assertEqual(self.db.memory_size(self.uid), 0)

    def test_history_limit(self):
        for i in range(30):
            self.db.save_message(self.uid, "user", f"msg-{i}")
        history = self.db.load_history(self.uid, 20)
        self.assertEqual(len(history), 20)
        self.assertEqual(history[0][1], "msg-10")
        self.assertEqual(history[-1][1], "msg-29")

    def test_usage_counts(self):
        before_total = self.db.count_usage()
        self.db.log_usage(self.uid, "gemini")
        self.db.log_usage(self.uid, "mimo")
        self.assertEqual(self.db.count_usage(), before_total + 2)
        self.assertEqual(self.db.count_usage_today() >= 2, True)

    def test_prefs(self):
        self.assertIsNone(self.db.get_pref(self.uid, "model"))
        self.db.set_pref(self.uid, "model", "mimo")
        self.assertEqual(self.db.get_pref(self.uid, "model"), "mimo")
        self.db.set_pref(self.uid, "model", "gemini")
        self.assertEqual(self.db.get_pref(self.uid, "model"), "gemini")


# ---------------------------------------------------------------------------
# Formatting & splitting
# ---------------------------------------------------------------------------

def _balanced(html_text: str) -> bool:
    """True if every tag in the snippet is properly closed."""
    return formatting._open_tags(html_text) == []


class TestFormatting(unittest.TestCase):

    def test_escape_html(self):
        self.assertEqual(formatting.format_response("<script>alert(1)</script>"),
                         "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_bold_italic_code(self):
        out = formatting.format_response("**bold** and *italic* and `code`")
        self.assertEqual(out, "<b>bold</b> and <i>italic</i> and <code>code</code>")

    def test_bold_does_not_break_inside_code(self):
        out = formatting.format_response("`a **b** c` and **real**")
        self.assertIn("<code>a **b** c</code>", out)
        self.assertIn("<b>real</b>", out)

    def test_code_fence_with_language(self):
        out = formatting.format_response("```python\nprint(1)\n```")
        self.assertEqual(out, "<pre>print(1)\n</pre>")

    def test_code_fence_without_language(self):
        out = formatting.format_response("```\nx = 1\n```")
        self.assertIn("<pre>", out)
        self.assertIn("x = 1", out)

    def test_math_asterisks_stay_literal(self):
        out = formatting.format_response("a * b * c")
        self.assertEqual(out, "a * b * c")

    def test_plain_text_passthrough(self):
        self.assertEqual(formatting.format_response("Hello there!"),
                         "Hello there!")


class TestSplitting(unittest.TestCase):

    def test_short_text_single_chunk(self):
        self.assertEqual(formatting.split_into_chunks("hello"), ["hello"])

    def test_empty_text(self):
        self.assertEqual(formatting.split_into_chunks("   "), [])

    def test_long_text_respects_limit(self):
        text = " ".join(f"word{n}" for n in range(2000))  # ~16 KB
        chunks = formatting.split_into_chunks(text)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), formatting.MAX_CHUNK)
            self.assertTrue(_balanced(chunk))
        # content is preserved (minus whitespace-collapsing at cut points)
        joined = " ".join(chunks)
        self.assertIn("word0", joined)
        self.assertIn("word1999", joined)

    def test_paragraph_boundaries_preferred(self):
        text = ("para one " * 300 + "\n\n" + "para two " * 300) * 4
        chunks = formatting.split_into_chunks(text)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), formatting.MAX_CHUNK)
            self.assertTrue(_balanced(chunk))

    def test_giant_code_block_stays_balanced(self):
        code = "<pre>" + ("x = 1\n" * 1500) + "</pre>"
        chunks = formatting.split_into_chunks(code)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertTrue(_balanced(chunk), chunk[:80])
            self.assertLessEqual(len(chunk), formatting.MAX_CHUNK + 50)

    def test_formatted_long_response_chunks_balanced(self):
        raw = "**Intro**\n\n" + "Line with some words. " * 400 + "\n\n" + \
              "```python\ndef f():\n    return 1\n```\n\n" + "Outro " * 300
        chunks = formatting.split_into_chunks(formatting.format_response(raw))
        for chunk in chunks:
            self.assertTrue(_balanced(chunk), chunk[:80])

    def test_strip_tags(self):
        self.assertEqual(formatting.strip_tags("<b>hi</b> &amp; bye"),
                         "hi &amp; bye")


# ---------------------------------------------------------------------------
# AI layer wiring (no network — fakes only)
# ---------------------------------------------------------------------------

class FakeOpenAIResponse:
    def __init__(self, content="mimo reply"):
        self._content = content
        self.choices = [SimpleNamespace(
            message=SimpleNamespace(content=self._content))]


class FakeOpenAI:
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        FakeOpenAI.instances.append(self)
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.last_kwargs = kwargs
        return FakeOpenAIResponse()


class FakeGenaiClient:
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        FakeGenaiClient.instances.append(self)
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, model, contents=None, config=None):
        self.last = {"model": model, "contents": contents, "config": config}
        return SimpleNamespace(text="gemini reply")


class TestAI(unittest.TestCase):

    def setUp(self):
        self._real_openai = ai.OpenAI
        self._real_client = ai.genai.Client
        ai.OpenAI = FakeOpenAI
        ai.genai.Client = FakeGenaiClient
        FakeOpenAI.instances = []
        FakeGenaiClient.instances = []
        self.provider = ai.AI()

    def tearDown(self):
        ai.OpenAI = self._real_openai
        ai.genai.Client = self._real_client

    def test_mimo_client_receives_base_url_without_chat_completions(self):
        self.provider.chat("mimo", "sys", [("user", "old")], "new")
        kwargs = FakeOpenAI.instances[0].kwargs
        self.assertEqual(kwargs["base_url"], "https://router.bynara.id/v1")
        self.assertFalse(kwargs["base_url"].endswith("/chat/completions"))
        self.assertEqual(kwargs["api_key"], config.MIMO_API_KEY)

    def test_mimo_messages_shape(self):
        self.provider.chat("mimo", "sys", [("user", "old"),
                                           ("assistant", "reply")], "new")
        create = FakeOpenAI.instances[0].last_kwargs
        self.assertEqual(create["model"], config.MIMO_MODEL)
        self.assertEqual(create["messages"], [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "old"},
            {"role": "assistant", "content": "reply"},
            {"role": "user", "content": "new"},
        ])

    def test_gemini_contents_and_system_instruction(self):
        self.provider.chat("gemini", "sys prompt",
                           [("user", "old"), ("assistant", "reply")], "new")
        last = FakeGenaiClient.instances[0].last
        self.assertEqual(last["model"], config.GEMINI_MODEL)
        roles = [c.role for c in last["contents"]]
        self.assertEqual(roles, ["user", "model", "user"])
        parts = [c.parts[0].text for c in last["contents"]]
        self.assertEqual(parts, ["old", "reply", "new"])
        self.assertEqual(
            last["config"].system_instruction, "sys prompt")

    def test_analyze_image_uses_blob(self):
        data = b"imaginary-jpeg"
        result = self.provider.analyze_image(data, "image/jpeg", "What?")
        self.assertEqual(result, "gemini reply")
        last = FakeGenaiClient.instances[0].last
        part = last["contents"][0].parts[1]
        self.assertEqual(part.inline_data.mime_type, "image/jpeg")
        self.assertEqual(part.inline_data.data, data)

    def test_transcribe_audio_uses_blob(self):
        data = b"imaginary-ogg"
        result = self.provider.transcribe_audio(data, "audio/ogg")
        self.assertEqual(result, "gemini reply")
        part = FakeGenaiClient.instances[0].last["contents"][0].parts[1]
        self.assertEqual(part.inline_data.mime_type, "audio/ogg")

    def test_unknown_provider(self):
        with self.assertRaises(ai.AIError):
            self.provider.chat("martians", "sys", [], "hi")

    def test_personas_exist(self):
        for key in ("general", "coder", "writer", "teacher", "creator"):
            self.assertIn(key, ai.PERSONAS)
            self.assertIn(ai.persona_label(key), ai.PERSONAS[key]["label"])
        prompt = ai.persona_system_prompt("coder")
        self.assertIn("software engineer", prompt)
        self.assertIn("Today's date is", prompt)


# ---------------------------------------------------------------------------
# Health server
# ---------------------------------------------------------------------------

class TestHealth(unittest.TestCase):

    def test_routes_via_flask_test_client(self):
        app = bot._create_flask_app()
        client = app.test_client()

        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Xeen AI Bot is running!",
                      response.get_data(as_text=True))

        response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(),
                         {"status": "ok", "service": "xeen-ai"})

    def test_real_socket_server_in_thread(self):
        # Free a port, then start the exact production health-server code
        # (the thread pattern used by main()) and hit it over TCP.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()

        original_port = config.PORT
        config.PORT = port
        try:
            thread = bot._start_health_thread()
            self.assertTrue(thread.is_alive())

            body = ""
            deadline = time.time() + 8
            while time.time() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port),
                                                  timeout=2) as conn:
                        conn.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n"
                                     b"Connection: close\r\n\r\n")
                        data = b""
                        while True:
                            chunk = conn.recv(4096)
                            if not chunk:
                                break
                            data += chunk
                        body = data.decode("utf-8", "ignore")
                    break
                except OSError:
                    time.sleep(0.2)
            self.assertIn("Xeen AI Bot is running!", body)
        finally:
            config.PORT = original_port


# ---------------------------------------------------------------------------
# Telegram handlers (no network)
# ---------------------------------------------------------------------------

class TestHandlers(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self._real_provider = bot.provider
        bot.provider = FakeProvider()
        self.fbot = FakeBot()
        self.ctx = FakeContext(self.fbot)

    def tearDown(self):
        bot.provider = self._real_provider

    def _update(self, user_id, text=None, photo=None, voice=None,
                audio=None, caption=None, callback=None):
        user = FakeUser(user_id, first_name="Test")
        chat = FakeChat(user_id)
        if callback is not None:
            query = FakeCallbackQuery(callback, user, chat)
            return FakeUpdate(callback_query=query, user=user, chat=chat), query
        message = FakeMessage(chat, text=text, message_id=user_id,
                              photo=photo, voice=voice, audio=audio,
                              caption=caption)
        return FakeUpdate(message=message, user=user, chat=chat), message

    async def test_callback_model_switching(self):
        update, _ = self._update(700001, callback="model:gemini")
        await bot.on_callback(update, self.ctx)
        self.assertEqual(bot.db.get_pref(700001, "model"), "gemini")

        update, query = self._update(700001, callback="model:mimo")
        await bot.on_callback(update, self.ctx)
        self.assertEqual(bot.db.get_pref(700001, "model"), "mimo")
        self.assertTrue(query.answered)
        self.assertGreater(len(query.edits), 0)
        self.assertIn("MiMo", query.edits[-1][0])

    async def test_callback_persona_switching(self):
        update, query = self._update(700002, callback="persona:coder")
        await bot.on_callback(update, self.ctx)
        self.assertEqual(bot.db.get_pref(700002, "persona"), "coder")
        self.assertIn("Coder", query.edits[-1][0])

        update, _ = self._update(700002, callback="persona:teacher")
        await bot.on_callback(update, self.ctx)
        self.assertEqual(bot.db.get_pref(700002, "persona"), "teacher")

    async def test_callback_menus_do_not_crash(self):
        for data in ("menu:main", "new:confirm", "new:no", "model:show",
                     "persona:show", "capabilities", "settings", "about",
                     "bogus:data"):
            update, _ = self._update(700003, callback=data)
            await bot.on_callback(update, self.ctx)
        self.assertEqual(bot.db.get_pref(700003, "model", "gemini"), "gemini")

    def test_static_texts_have_no_markdown_asterisks(self):
        # Menu texts are sent with parse_mode=HTML, so any leftover
        # markdown "*...*" would render literally.
        for text in (bot.WELCOME, bot.HELP, bot.CAPABILITIES, bot.ABOUT,
                     bot.SETTINGS, bot.MODEL_MENU, bot.PERSONA_MENU):
            self.assertNotIn("*", text, text[:60])

    async def test_menus_use_html_parse_mode(self):
        # /help and /model contain <b>/<code> tags — must be sent as HTML
        update, message = self._update(700013)
        await bot.cmd_help(update, self.ctx)
        self.assertEqual(message.replies[0][1].get("parse_mode"),
                         "HTML")

        update, message = self._update(700013)
        await bot.cmd_model(update, self.ctx)
        self.assertEqual(message.replies[0][1].get("parse_mode"),
                         "HTML")

        update, query = self._update(700013, callback="model:mimo")
        await bot.on_callback(update, self.ctx)
        self.assertEqual(query.edits[-1][1].get("parse_mode"), "HTML")

    async def test_new_confirm_clears_memory(self):
        bot.db.save_message(700004, "user", "secret thought")
        update, query = self._update(700004, callback="new:yes")
        await bot.on_callback(update, self.ctx)
        self.assertEqual(bot.db.memory_size(700004), 0)
        self.assertIn("cleared", query.edits[-1][0].lower())

    async def test_text_pipeline(self):
        update, message = self._update(700005, text="hi there")
        await bot.on_text(update, self.ctx)

        # user + assistant message stored, usage logged
        history = bot.db.load_history(700005, 100)
        self.assertEqual(history[0], ("user", "hi there"))
        self.assertEqual(history[1][1], "Hello **world** from gemini!")
        self.assertEqual(bot.db.memory_size(700005), 2)

        # reply delivered as formatted HTML
        sent_texts = [t for (_, t, _) in self.fbot.sent]
        self.assertTrue(any("<b>world</b>" in t for t in sent_texts))

    async def test_audio_file_pipeline(self):
        audio = SimpleNamespace(file_id="audio123")
        update, message = self._update(700020, audio=audio)
        await bot.on_voice(update, self.ctx)
        bot_texts = [t for (_, t, _) in self.fbot.sent]
        self.assertTrue(any("This is a test transcript" in t
                            for t in bot_texts))

    async def test_photo_pipeline(self):
        photo = [SimpleNamespace(file_id="small"),
                 SimpleNamespace(file_id="large")]
        update, message = self._update(700006, photo=photo,
                                       caption="What is happening here?")
        await bot.on_photo(update, self.ctx)

        # header via chat.send_message, analysis content via bot.send_message
        chat_texts = [t for (t, _) in message.chat.sent]
        bot_texts = [t for (_, t, _) in self.fbot.sent]
        self.assertTrue(any("Image Analysis" in t for t in chat_texts))
        self.assertTrue(any("cat on a laptop" in t for t in bot_texts))
        # stored as a text placeholder (no raw images in memory)
        history = bot.db.load_history(700006, 100)
        self.assertEqual(history[0][0], "user")
        self.assertIn("[🖼️ Image]", history[0][1])

    async def test_voice_pipeline(self):
        voice = SimpleNamespace(file_id="voice123")
        update, message = self._update(700007, voice=voice)
        await bot.on_voice(update, self.ctx)

        chat_texts = [t for (t, _) in message.chat.sent]
        bot_texts = [t for (_, t, _) in self.fbot.sent]
        self.assertTrue(any("Transcript" in t for t in chat_texts))
        self.assertTrue(any("This is a test transcript" in t
                            for t in bot_texts))
        # transcript then fed back to the AI for an answer
        self.assertTrue(any("Hello" in t for t in bot_texts))

    async def test_admin_allowed_and_denied(self):
        # allowed
        update, message = self._update(int(os.environ["ADMIN_ID"]))
        await bot.cmd_admin(update, self.ctx)
        joined = "\n".join(t for (t, _) in message.replies)
        self.assertIn("Xeen AI Admin", joined)
        self.assertIn("Total users", joined)

        # denied
        update, message = self._update(999999)
        await bot.cmd_admin(update, self.ctx)
        joined = "\n".join(t for (t, _) in message.replies)
        self.assertIn("Access denied", joined)

    async def test_id_command(self):
        update, message = self._update(424242)
        await bot.cmd_id(update, self.ctx)
        joined = "\n".join(t for (t, _) in message.replies)
        self.assertIn("424242", joined)

    async def test_status_command(self):
        update, message = self._update(700008)
        bot.db.set_pref(700008, "persona", "writer")
        bot.db.set_pref(700008, "model", "mimo")
        await bot.cmd_status(update, self.ctx)
        joined = "\n".join(t for (t, _) in message.replies)
        self.assertIn("Your Status", joined)
        self.assertIn("MiMo", joined)
        self.assertIn("Writer", joined)

    async def test_new_command_clears(self):
        bot.db.save_message(700009, "user", "remember this")
        update, message = self._update(700009)
        await bot.cmd_new(update, self.ctx)
        self.assertEqual(bot.db.memory_size(700009), 0)
        joined = "\n".join(t for (t, _) in message.replies)
        self.assertIn("cleared", joined.lower())

    async def test_rate_limiting(self):
        bot._last_msg.clear()
        update, _ = self._update(700010, text="first")
        await bot.on_text(update, self.ctx)   # allowed
        update, message = self._update(700010, text="second")
        await bot.on_text(update, self.ctx)   # blocked (within 1.5s)
        joined = "\n".join(t for (t, _) in message.chat.sent)
        self.assertIn("slow down", joined)

    async def test_admin_exempt_from_rate_limit(self):
        bot._last_msg.clear()
        admin_id = int(os.environ["ADMIN_ID"])
        for _ in range(3):
            update, _ = self._update(admin_id, text="fast")
            await bot.on_text(update, self.ctx)
        self.assertNotIn("slow down", "\n".join(
            t for (t, _) in update.effective_chat.sent))

    async def test_empty_text_is_handled(self):
        update, message = self._update(700011, text="   ")
        await bot.on_text(update, self.ctx)
        joined = "\n".join(t for (t, _) in message.chat.sent)
        self.assertIn("couldn't read", joined)

    async def test_other_media_friendly_note(self):
        update, message = self._update(700012)
        await bot.on_other(update, self.ctx)
        joined = "\n".join(t for (t, _) in message.chat.sent)
        self.assertIn("text messages", joined)


# ---------------------------------------------------------------------------
# Security helpers
# ---------------------------------------------------------------------------

class TestSanitize(unittest.TestCase):

    def test_redacts_token(self):
        dirty = f"error with token {os.environ['TELEGRAM_BOT_TOKEN']} inside"
        clean = bot.sanitize(dirty)
        self.assertNotIn(os.environ["TELEGRAM_BOT_TOKEN"], clean)
        self.assertIn("[REDACTED]", clean)

    def test_redacts_api_keys(self):
        for key in (config.GEMINI_API_KEY, config.MIMO_API_KEY):
            self.assertNotIn(key, bot.sanitize(f"key={key}"))

    def test_guess_audio_mime(self):
        self.assertEqual(bot._guess_audio_mime(
            SimpleNamespace(mime_type=None, file_name="voice.mp3")),
            "audio/mpeg")
        self.assertEqual(bot._guess_audio_mime(
            SimpleNamespace(mime_type="audio/ogg", file_name="x.opus")),
            "audio/ogg")

    def test_sanitize_preserves_normal_text(self):
        self.assertIn("hello", bot.sanitize("hello world"))


# ---------------------------------------------------------------------------
# Application assembly
# ---------------------------------------------------------------------------

class TestApplication(unittest.TestCase):

    def test_build_application(self):
        application = bot.build_application()
        self.assertIsNotNone(application)
        # All handlers registered
        handlers = [h.callback.__name__ for h in
                    application.handlers[0]] + \
                   [h.callback.__name__ for h in
                    application.handlers.get(1, [])]
        for name in ("cmd_start", "cmd_help", "cmd_new", "cmd_model",
                     "cmd_persona", "cmd_status", "cmd_id", "cmd_admin",
                     "on_callback", "on_photo", "on_voice", "on_text",
                     "on_other"):
            self.assertIn(name, handlers)
        # Error handler registered separately
        self.assertIn(bot.error_handler, application.error_handlers)


if __name__ == "__main__":
    unittest.main()
