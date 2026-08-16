"""
Xeen AI — safe Telegram HTML formatting and long-message splitting.

Why this module exists
----------------------
AI output must never break Telegram's HTML parser (which would throw a
Telegram error), and Telegram messages are limited to 4096 characters.

Strategy
--------
1.  HTML-escape ALL AI content first, so stray <, >, &, quotes are inert.
2.  Apply a small, safe subset of formatting afterwards:
        ```code```  ->  <pre>...</pre>
        `code`      ->  <code>...</code>
        **bold**    ->  <b>...</b>
        *italic*    ->  <i>...</i>
3.  Split long messages into chunks of ~3900 characters at paragraph /
    newline boundaries, closing any open tags at the end of each chunk and
    re-opening them at the start of the next, so every chunk is valid HTML.
"""

import html
import re

# Telegram hard limit is 4096; we stay comfortably below it.
MAX_CHUNK = 3900

# The only tags this module ever emits.
_TAG_RE = re.compile(r"</?(b|i|code|pre)>")


# ---------------------------------------------------------------------------
# Escaping / formatting
# ---------------------------------------------------------------------------

def escape(text) -> str:
    """Escape text so it is safe inside Telegram HTML messages."""
    return html.escape(str(text))


def _inline_format(text: str) -> str:
    """
    Format inline code spans, bold and italic on already-escaped text.
    Code spans are protected with placeholders first so ** inside them is
    never converted to bold.
    """
    code_spans: list = []

    def _store(match: re.Match) -> str:
        code_spans.append(match.group(1))
        return f"\x00{len(code_spans) - 1}\x00"

    text = re.sub(r"`([^`]+)`", _store, text)

    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)
    # italic: single * ... * where the content starts and ends with a
    # non-space character, so plain math like "a * b * c" stays literal
    text = re.sub(r"(?<!\*)\*(\S(?:[^*\n]*?\S)?)\*(?!\*)", r"<i>\1</i>", text)

    def _restore(match: re.Match) -> str:
        return "<code>" + code_spans[int(match.group(1))] + "</code>"

    text = re.sub(r"\x00(\d+)\x00", _restore, text)
    return text


def format_response(text) -> str:
    """
    Turn raw AI output into safe Telegram HTML.

    - The whole string is HTML-escaped first.
    - ```fenced code blocks``` become <pre> blocks; an optional language tag
      on the first line of a fence is dropped.
    - Inline `code`, **bold** and *italic* are applied outside fences.
    """
    text = escape(text)
    blocks = text.split("```")
    out: list = []
    for index, block in enumerate(blocks):
        if index % 2 == 1:
            # Inside a code fence: drop an optional leading language tag.
            lines = block.split("\n", 1)
            content = block
            if len(lines) == 2 and re.fullmatch(r"[A-Za-z0-9_+\-]{1,12}", lines[0].strip()):
                content = lines[1]
            out.append("<pre>" + content + "</pre>")
        else:
            out.append(_inline_format(block))
    return "".join(out)


def strip_tags(text: str) -> str:
    """Very small tag stripper, used as a plain-text fallback."""
    return re.sub(r"<[^>]+>", "", text)


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------

def _open_tags(text: str) -> list:
    """Return the list of currently-open tags at the end of `text`."""
    stack: list = []
    for match in _TAG_RE.finditer(text):
        tag, name = match.group(0), match.group(1)
        if tag.startswith("</"):
            if stack and stack[-1] == name:
                stack.pop()
            else:
                stack = []  # unbalanced input; give up balancing
        else:
            stack.append(name)
    return stack


def _find_cut(text: str, limit: int) -> int:
    """
    Find the best place to cut `text` so the first chunk is <= `limit`.

    Prefers paragraph breaks, then newlines, then spaces. Never cuts inside
    a <pre> code block unless the block itself is longer than `limit`.
    """
    limit = min(limit, len(text))
    candidates = [limit]

    match = text.rfind("\n\n", 0, limit)
    if match != -1:
        candidates.append(match + 2)
    match = text.rfind("\n", 0, limit)
    if match != -1:
        candidates.append(match + 1)
    match = text.rfind(" ", 0, limit)
    if match != -1:
        candidates.append(match + 1)

    for cut in sorted(set(candidates), reverse=True):
        if cut <= 0:
            continue
        if "pre" in _open_tags(text[:cut]):
            continue  # inside a code block — look for an earlier break
        return cut
    return limit  # giant single code block: cut anyway, tags are repaired


def split_into_chunks(text, limit: int = MAX_CHUNK) -> list:
    """
    Split formatted HTML text into chunks of at most `limit` characters.

    Each chunk is valid, balanced HTML: open tags are closed at the end of a
    chunk and re-opened at the start of the next one.
    """
    text = str(text).strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    chunks: list = []
    while len(text) > limit:
        cut = _find_cut(text, limit)
        if cut <= 0:
            cut = limit
        chunk, rest = text[:cut], text[cut:]

        opens = _open_tags(chunk)
        if opens:
            closes = "".join(f"</{tag}>" for tag in reversed(opens))
            chunk += closes
            rest = "".join(f"<{tag}>" for tag in opens) + rest

        chunks.append(chunk)
        text = rest

    if text:
        chunks.append(text)
    return chunks
