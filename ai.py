"""
Xeen AI — AI provider layer.

Two providers, both fully configurable from environment variables:

* ✨ Gemini  — official google-genai SDK (text, images, audio).
* 🧠 MiMo    — OpenAI-compatible client pointed at the NaraRouter base URL.

The NaraRouter base URL is used exactly as configured, e.g.
    https://router.bynara.id/v1
and the OpenAI SDK appends "/chat/completions" itself. We never append it.

Personas live here too, because each persona is just a system instruction
that is applied dynamically to the chosen provider.
"""

import logging
from datetime import date

from google import genai
from google.genai import types as gtypes
from openai import OpenAI

import config

logger = logging.getLogger("xeen")


class AIError(Exception):
    """A user-visible, safe error raised by the AI layer."""


# ---------------------------------------------------------------------------
# Personas (applied dynamically as the system instruction)
# ---------------------------------------------------------------------------

PERSONAS = {
    "general": {
        "label": "🤖 General",
        "name": "General",
        "prompt": (
            "You are Xeen AI, a friendly, helpful and intelligent personal "
            "assistant. Give clear, accurate and well-structured answers. "
            "Be warm, concise and practical, and use examples when they help. "
            "If the user asks who you are, say you are Xeen AI."
        ),
    },
    "coder": {
        "label": "💻 Coder",
        "name": "Coder",
        "prompt": (
            "You are Xeen AI acting as a senior software engineer and expert "
            "programmer. Always provide secure, correct and runnable code. "
            "Explain your reasoning clearly, suggest good architecture and "
            "help debug problems. Prefer well-tested, readable solutions over "
            "clever hacks. Wrap any code in triple backticks with a language "
            "tag."
        ),
    },
    "writer": {
        "label": "✍️ Writer",
        "name": "Writer",
        "prompt": (
            "You are Xeen AI acting as a creative writer and scriptwriter. "
            "Produce natural, vivid language, strong hooks, believable "
            "dialogue and compelling stories. Adapt your tone to the user's "
            "request (blog post, story, script, captions, poem...). Keep "
            "everything engaging and readable."
        ),
    },
    "teacher": {
        "label": "📚 Teacher",
        "name": "Teacher",
        "prompt": (
            "You are Xeen AI acting as a patient, encouraging teacher. "
            "Explain difficult topics simply, step by step, with concrete "
            "examples and analogies. Check the learner's understanding and "
            "rephrase when needed. Never talk down to the learner."
        ),
    },
    "creator": {
        "label": "🎬 Creator",
        "name": "Creator",
        "prompt": (
            "You are Xeen AI acting as a content strategist and creator "
            "coach for YouTube, Facebook, TikTok/Reels/Shorts and other "
            "platforms. Focus on hooks, retention, storytelling, scripts, "
            "thumbnail ideas, formats and content calendars. Give practical, "
            "platform-specific advice."
        ),
    },
}

DEFAULT_PERSONA = "general"


def persona_label(key: str) -> str:
    """Return the emoji + name label for a persona key."""
    persona = PERSONAS.get(key)
    return persona["label"] if persona else PERSONAS[DEFAULT_PERSONA]["label"]


def persona_system_prompt(key: str) -> str:
    """Build the system instruction for a persona (with today's date)."""
    persona = PERSONAS.get(key) or PERSONAS[DEFAULT_PERSONA]
    return (
        f"{persona['prompt']}\n\n"
        f"Today's date is {date.today().isoformat()}."
    )


# ---------------------------------------------------------------------------
# AI client
# ---------------------------------------------------------------------------

class AI:
    """Thin wrapper around both providers. Clients are created lazily."""

    def __init__(self):
        self._gemini = None
        self._mimo = None

    # -- clients ------------------------------------------------------------

    def _gemini_client(self):
        if self._gemini is None:
            self._gemini = genai.Client(api_key=config.GEMINI_API_KEY)
        return self._gemini

    def _mimo_client(self):
        if self._mimo is None:
            self._mimo = OpenAI(
                api_key=config.MIMO_API_KEY,
                base_url=config.MIMO_BASE_URL,
                max_retries=1,  # don't hammer the router on transient errors
            )
        return self._mimo

    # -- public API ---------------------------------------------------------

    def chat(self, provider: str, system_prompt: str,
             history: list, user_text: str) -> str:
        """
        Send `user_text` (with optional `history`) to the chosen provider.

        `history` is a list of (role, content) tuples in chat order,
        role being "user" or "assistant".
        """
        provider = (provider or config.DEFAULT_MODEL).strip().lower()
        if provider == "gemini":
            return self._gemini_chat(system_prompt, history, user_text)
        if provider == "mimo":
            return self._mimo_chat(system_prompt, history, user_text)
        raise AIError(f"Unknown AI provider: '{provider}'")

    def analyze_image(self, image_bytes: bytes, mime_type: str,
                      prompt: str) -> str:
        """
        Image understanding — always handled by Gemini (the multimodal
        provider). Returns the analysis text.
        """
        parts = [
            gtypes.Part(text=prompt),
            gtypes.Part(inline_data=gtypes.Blob(
                mime_type=mime_type, data=image_bytes)),
        ]
        try:
            response = self._gemini_client().models.generate_content(
                model=config.GEMINI_MODEL,
                contents=[gtypes.Content(parts=parts)],
                config=gtypes.GenerateContentConfig(max_output_tokens=4096),
            )
        except Exception as exc:  # noqa: BLE001 - converted to safe error
            logger.error("Gemini image analysis failed: %s",
                         _safe_exc(config.GEMINI_API_KEY, exc))
            raise AIError(
                "🖼️ Image analysis failed. The Gemini API may be busy or the "
                f"model '{config.GEMINI_MODEL}' may not support images. "
                "Please try again in a moment."
            ) from exc
        return _require_text(response, "Gemini")

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str) -> str:
        """
        Voice transcription — always handled by Gemini. Returns the raw
        transcript.
        """
        parts = [
            gtypes.Part(text=(
                "Transcribe this audio message verbatim. Output only the "
                "spoken words, no commentary.")),
            gtypes.Part(inline_data=gtypes.Blob(
                mime_type=mime_type, data=audio_bytes)),
        ]
        try:
            response = self._gemini_client().models.generate_content(
                model=config.GEMINI_MODEL,
                contents=[gtypes.Content(parts=parts)],
                config=gtypes.GenerateContentConfig(max_output_tokens=4096),
            )
        except Exception as exc:  # noqa: BLE001 - converted to safe error
            logger.error("Gemini audio transcription failed: %s",
                         _safe_exc(config.GEMINI_API_KEY, exc))
            raise AIError(
                "🎙️ I couldn't transcribe that voice note. The file format "
                "may be unsupported or the Gemini API is busy. Please try "
                "again."
            ) from exc
        return _require_text(response, "Gemini")

    def ping(self, provider: str) -> str:
        """
        Minimal live check against a provider (used by the startup
        self-check and by self_check.py). Returns a short confirmation.
        """
        provider = provider.strip().lower()
        if provider == "gemini":
            response = self._gemini_client().models.generate_content(
                model=config.GEMINI_MODEL,
                contents="Reply with the single word: OK",
                config=gtypes.GenerateContentConfig(max_output_tokens=10),
            )
            return _require_text(response, "Gemini").strip()
        if provider == "mimo":
            response = self._mimo_client().chat.completions.create(
                model=config.MIMO_MODEL,
                messages=[{"role": "user",
                           "content": "Reply with the single word: OK"}],
                max_tokens=10,
                timeout=60.0,
            )
            return _content_or_raise(response)
        raise AIError(f"Unknown AI provider: '{provider}'")

    # -- Gemini -------------------------------------------------------------

    def _gemini_chat(self, system_prompt: str, history: list,
                     user_text: str) -> str:
        contents = []
        for role, content in history:
            gemini_role = "user" if role == "user" else "model"
            contents.append(gtypes.Content(
                role=gemini_role, parts=[gtypes.Part(text=content)]))
        contents.append(gtypes.Content(
            role="user", parts=[gtypes.Part(text=user_text)]))

        try:
            response = self._gemini_client().models.generate_content(
                model=config.GEMINI_MODEL,
                contents=contents,
                config=gtypes.GenerateContentConfig(
                    system_instruction=system_prompt,
                    max_output_tokens=4096,
                ),
            )
        except Exception as exc:  # noqa: BLE001 - converted to safe error
            logger.error("Gemini chat failed: %s",
                         _safe_exc(config.GEMINI_API_KEY, exc))
            raise AIError(
                "⚠️ The Gemini request failed. This usually means the model "
                f"ID '{config.GEMINI_MODEL}' is invalid or the API key is "
                "wrong. Check GEMINI_MODEL and GEMINI_API_KEY in your "
                "environment and try again."
            ) from exc
        return _require_text(response, "Gemini")

    # -- MiMo / NaraRouter --------------------------------------------------

    def _mimo_chat(self, system_prompt: str, history: list,
                   user_text: str) -> str:
        messages = [{"role": "system", "content": system_prompt}]
        for role, content in history:
            openai_role = "user" if role == "user" else "assistant"
            messages.append({"role": openai_role, "content": content})
        messages.append({"role": "user", "content": user_text})

        try:
            response = self._mimo_client().chat.completions.create(
                model=config.MIMO_MODEL,
                messages=messages,
                max_tokens=2048,
                timeout=90.0,
            )
        except Exception as exc:  # noqa: BLE001 - converted to safe error
            logger.error("MiMo chat failed (base=%s): %s",
                         config.MIMO_BASE_URL,
                         _safe_exc(config.MIMO_API_KEY, exc))
            raise AIError(
                "⚠️ The MiMo request failed. Check MIMO_API_KEY, "
                f"MIMO_BASE_URL and MIMO_MODEL ('{config.MIMO_MODEL}') in "
                "your environment and try again."
            ) from exc
        return _content_or_raise(response)

    # -- helpers ------------------------------------------------------------


def _content_or_raise(response) -> str:
    """Extract text from an OpenAI-compatible response object."""
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError):
        raise AIError("The AI returned an unreadable response. Please try "
                      "again.") from None
    if not content or not str(content).strip():
        raise AIError("The AI returned an empty response. Please try again.")
    return str(content)


def _require_text(response, provider_name: str) -> str:
    """Extract .text from a google-genai response, with a safe error."""
    try:
        text = response.text
    except Exception:  # noqa: BLE001 - blocked / empty responses raise here
        raise AIError(
            f"The {provider_name} model did not return any content. It may "
            "have been blocked by safety filters or the model may be "
            "unavailable. Please rephrase or try again."
        ) from None
    if not text or not str(text).strip():
        raise AIError(
            f"The {provider_name} model returned an empty response. Please "
            "try again."
        )
    return str(text)


def _safe_exc(secret: str, exc: Exception) -> str:
    """Stringify an exception with secrets redacted (for logs only)."""
    message = str(exc)
    if secret:
        message = message.replace(secret, "[REDACTED]")
    return f"{type(exc).__name__}: {message}"
