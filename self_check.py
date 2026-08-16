#!/usr/bin/env python3
"""
✨ Xeen AI — live provider self-check.

Run this with your REAL API keys configured (in .env or exported) to verify
that both AI providers actually respond:

    python self_check.py

This is the honest way to confirm your keys and model IDs are valid before
deploying. It makes one tiny request to each provider.
"""

import sys

import config
from ai import AI, AIError


def main() -> int:
    problems = config.validate()
    if problems:
        print("❌ Configuration problems found:")
        for problem in problems:
            print(f"   • {problem}")
        print("\n👉 Copy .env.example to .env, fill in your real keys, "
              "then run this again.")
        return 1

    provider = AI()

    print(f"✨ Testing Gemini (model: {config.GEMINI_MODEL}) …")
    try:
        reply = provider.ping("gemini")
        print(f"   ✅ OK — reply: {reply[:60]!r}")
    except Exception as exc:  # noqa: BLE001 - report and continue
        print(f"   ❌ FAILED — {type(exc).__name__}: "
              f"{str(exc).replace(config.GEMINI_API_KEY, '[REDACTED]')}")
        print("   Check GEMINI_API_KEY and GEMINI_MODEL.")

    print(f"🧠 Testing MiMo via NaraRouter (base: {config.MIMO_BASE_URL}, "
          f"model: {config.MIMO_MODEL}) …")
    try:
        reply = provider.ping("mimo")
        print(f"   ✅ OK — reply: {reply[:60]!r}")
    except Exception as exc:  # noqa: BLE001 - report and continue
        print(f"   ❌ FAILED — {type(exc).__name__}: "
              f"{str(exc).replace(config.MIMO_API_KEY, '[REDACTED]')}")
        print("   Check MIMO_API_KEY, MIMO_BASE_URL and MIMO_MODEL.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
