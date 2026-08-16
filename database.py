"""
Xeen AI — SQLite persistence layer.

Tables
------
users   : user_id, username, first_name, joined_at
memory  : per-user conversation history (role: user | assistant)
usage   : one row per AI request (for admin statistics)
prefs   : per-user preferences (model, persona)

Only parameterized SQL is used. Untrusted values are NEVER concatenated
into queries. No secrets are ever stored here.
"""

import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    username   TEXT,
    first_name TEXT,
    joined_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS memory (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS usage (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    model      TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS prefs (
    user_id INTEGER NOT NULL,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);

CREATE INDEX IF NOT EXISTS idx_memory_user ON memory(user_id);
CREATE INDEX IF NOT EXISTS idx_usage_user  ON usage(user_id);
"""


class Database:
    """Thread-safe SQLite wrapper for Xeen AI."""

    def __init__(self, path: str = "memory.db"):
        self.path = path
        self._lock = threading.Lock()
        self._init_db()

    # -- internal helpers ---------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA)
                conn.commit()
            finally:
                conn.close()

    # -- users --------------------------------------------------------------

    def upsert_user(self, user_id: int, username: str = None,
                    first_name: str = None) -> None:
        """Insert the user on first contact, or refresh name fields."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO users (user_id, username, first_name, joined_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        username    = excluded.username,
                        first_name  = excluded.first_name
                    """,
                    (user_id, username, first_name, time.time()),
                )
                conn.commit()
            finally:
                conn.close()

    def count_users(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()
                return int(row["n"])
            finally:
                conn.close()

    # -- memory -------------------------------------------------------------

    def save_message(self, user_id: int, role: str, content: str) -> None:
        """Store one conversation message (role: 'user' or 'assistant')."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO memory (user_id, role, content, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, role, content, time.time()),
                )
                conn.commit()
            finally:
                conn.close()

    def load_history(self, user_id: int, limit: int = 20) -> list:
        """
        Return the most recent `limit` messages as a list of
        (role, content) tuples, oldest first (chat order).
        """
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT role, content FROM memory
                    WHERE user_id = ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (user_id, limit),
                ).fetchall()
            finally:
                conn.close()
        return list(reversed([(row["role"], row["content"]) for row in rows]))

    def memory_size(self, user_id: int) -> int:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM memory WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                return int(row["n"])
            finally:
                conn.close()

    def clear_history(self, user_id: int) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM memory WHERE user_id = ?", (user_id,))
                conn.commit()
            finally:
                conn.close()

    # -- usage --------------------------------------------------------------

    def log_usage(self, user_id: int, model: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO usage (user_id, model, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (user_id, model, time.time()),
                )
                conn.commit()
            finally:
                conn.close()

    def count_usage(self) -> int:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT COUNT(*) AS n FROM usage").fetchone()
                return int(row["n"])
            finally:
                conn.close()

    def count_usage_today(self) -> int:
        """AI requests since the start of today (local time)."""
        now = time.localtime()
        start_of_day = time.mktime(
            (now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM usage WHERE created_at >= ?",
                    (start_of_day,),
                ).fetchone()
                return int(row["n"])
            finally:
                conn.close()

    # -- preferences --------------------------------------------------------

    def get_pref(self, user_id: int, key: str, default: str = None) -> str:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT value FROM prefs WHERE user_id = ? AND key = ?",
                    (user_id, key),
                ).fetchone()
            finally:
                conn.close()
        return row["value"] if row else default

    def set_pref(self, user_id: int, key: str, value: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO prefs (user_id, key, value) VALUES (?, ?, ?)
                    ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value
                    """,
                    (user_id, key, value),
                )
                conn.commit()
            finally:
                conn.close()
