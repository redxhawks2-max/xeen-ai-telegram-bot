"""
Xeen AI — configuration.

EVERYTHING sensitive lives in environment variables (or the local .env file).
No API keys, bot tokens or passwords are ever hardcoded in this project.

The .env file is loaded automatically by python-dotenv. On Render, the same
variables are set from the dashboard "Environment" section, so no .env is
needed there.
"""

import os

from dotenv import load_dotenv

# Load variables from a local .env file (if present). Existing environment
# variables always win, which is exactly what we want on Render.
load_dotenv()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _int_env(name: str, default: int) -> int:
    """Read an integer environment variable, falling back to `default`."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    """Read a float environment variable, falling back to `default`."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

# ---------------------------------------------------------------------------
# Google Gemini (official google-genai SDK)
# ---------------------------------------------------------------------------

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# Model IDs are configurable — the user pastes the exact model ID from their
# Google AI Studio account. This fallback is only used when GEMINI_MODEL is
# left empty in .env.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-2.5-flash"

# ---------------------------------------------------------------------------
# MiMo via NaraRouter (OpenAI-compatible endpoint)
# ---------------------------------------------------------------------------

MIMO_API_KEY = os.getenv("MIMO_API_KEY", "").strip()

# IMPORTANT: the OpenAI client receives exactly this base URL.
# The SDK appends "/chat/completions" itself — we must NEVER append it here.
MIMO_BASE_URL = os.getenv(
    "MIMO_BASE_URL", "https://router.bynara.id/v1"
).strip().rstrip("/")

# MiMo model ID is configurable (e.g. "mimo-v2.5-pro"). Do not assume a
# single model is permanently correct — change it from .env without touching
# any Python code.
MIMO_MODEL = os.getenv("MIMO_MODEL", "").strip() or "mimo-v2.5-pro"

# ---------------------------------------------------------------------------
# Bot behaviour
# ---------------------------------------------------------------------------

# Which provider to use for new users: "gemini" or "mimo".
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "gemini").strip().lower()
if DEFAULT_MODEL not in ("gemini", "mimo"):
    DEFAULT_MODEL = "gemini"

# Only this many most-recent messages are sent to the AI as conversation
# memory (per user).
MAX_HISTORY = _int_env("MAX_HISTORY", 20)

# Minimum seconds between two messages from the same non-admin user.
RATE_LIMIT_SECONDS = _float_env("RATE_LIMIT_SECONDS", 1.5)

# Telegram numeric user ID allowed to use /admin (e.g. "123456789").
# Leave empty to disable the admin command entirely.
ADMIN_ID = os.getenv("ADMIN_ID", "").strip()

# ---------------------------------------------------------------------------
# HTTP health server (required by Render Web Service)
# ---------------------------------------------------------------------------

PORT = _int_env("PORT", 10000)

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

DB_PATH = os.getenv("DB_PATH", "memory.db")

# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

# Values that MUST be present for the bot to run at all.
_REQUIRED = [
    ("TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN),
    ("GEMINI_API_KEY", GEMINI_API_KEY),
    ("MIMO_API_KEY", MIMO_API_KEY),
]


def missing_env_vars() -> list:
    """Return the names of required-but-missing environment variables."""
    return [name for name, value in _REQUIRED if not value]


def validate() -> list:
    """
    Return a list of human-readable configuration problems.
    An empty list means the configuration looks OK.
    """
    problems = list(missing_env_vars())

    if MIMO_BASE_URL and not MIMO_BASE_URL.startswith(("http://", "https://")):
        problems.append(
            "MIMO_BASE_URL must start with http:// or https:// "
            f"(got '{MIMO_BASE_URL}')"
        )
    if MIMO_BASE_URL and MIMO_BASE_URL.endswith("/chat/completions"):
        problems.append(
            "MIMO_BASE_URL must be the base URL only "
            "(e.g. https://router.bynara.id/v1). Do NOT append "
            "/chat/completions — the OpenAI client adds it automatically."
        )
    if DEFAULT_MODEL not in ("gemini", "mimo"):
        problems.append(
            f"DEFAULT_MODEL must be 'gemini' or 'mimo' (got '{DEFAULT_MODEL}')"
        )
    return problems
