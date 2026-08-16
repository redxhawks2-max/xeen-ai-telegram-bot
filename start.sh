#!/usr/bin/env bash
# ============================================================================
#  ✨ Xeen AI — local / Termux launcher
#  Usage:  ./start.sh
#  (Render uses "python bot.py" directly as its Start Command — see README.)
# ============================================================================
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -f ".env" ]; then
  echo "⚠️  .env file not found."
  echo "👉 Copy .env.example to .env and fill in your API keys first:"
  echo "      cp .env.example .env"
  exit 1
fi

echo "🚀 Starting Xeen AI Telegram bot..."
exec python bot.py
