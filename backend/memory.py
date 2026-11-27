"""Conversation history + durable facts, stored in SQLite (no extra services)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Dict, List

from config import settings

_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(settings.db_path, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                session   TEXT NOT NULL,
                role      TEXT NOT NULL,
                content   TEXT NOT NULL,
                model     TEXT DEFAULT '',
                created   REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session);

            CREATE TABLE IF NOT EXISTS facts (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                text      TEXT NOT NULL,
                created   REAL NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts
            USING fts5(text, content='facts', content_rowid='id');

            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        _conn.commit()
    return _conn


# ---------------------------------------------------------------------------
# Conversation history
# ---------------------------------------------------------------------------


def add_message(session: str, role: str, content: str, model: str = "") -> None:
    db = _db()
    db.execute(
        "INSERT INTO messages (session, role, content, model, created)"
        " VALUES (?, ?, ?, ?, ?)",
        (session, role, content, model, time.time()),
    )
    db.commit()


def history(session: str, limit: int = 20) -> List[Dict[str, str]]:
    rows = _db().execute(
        "SELECT role, content FROM messages WHERE session = ?"
        " ORDER BY id DESC LIMIT ?",
        (session, limit),
    ).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def list_sessions(limit: int = 30) -> List[Dict[str, object]]:
    rows = _db().execute(
        "SELECT session, MAX(created) AS last, COUNT(*) AS n"
        " FROM messages GROUP BY session ORDER BY last DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [{"session": r["session"], "last": r["last"], "count": r["n"]} for r in rows]


# ---------------------------------------------------------------------------
# Durable facts (long-term memory)
# ---------------------------------------------------------------------------


def store_fact(text: str) -> None:
    db = _db()
    cur = db.execute(
        "INSERT INTO facts (text, created) VALUES (?, ?)", (text, time.time())
    )
    db.execute(
        "INSERT INTO facts_fts (rowid, text) VALUES (?, ?)", (cur.lastrowid, text)
    )
    db.commit()


def _tokenize(query: str) -> str:
    cleaned = "".join(c if c.isalnum() else " " for c in query)
    return " OR ".join(f'"{t}"' for t in cleaned.split() if t)


def search_facts(query: str, limit: int = 5) -> List[str]:
    expr = _tokenize(query)
    if not expr:
        return []
    try:
        rows = _db().execute(
            "SELECT f.text FROM facts_fts JOIN facts f ON f.id = facts_fts.rowid"
            " WHERE facts_fts MATCH ? ORDER BY rank LIMIT ?",
            (expr, limit),
        ).fetchall()
    except sqlite3.Error:
        return []
    return [r["text"] for r in rows]


def recent_facts(limit: int = 10) -> List[str]:
    rows = _db().execute(
        "SELECT text FROM facts ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [r["text"] for r in rows]


# ---------------------------------------------------------------------------
# Key/value bookkeeping (reflection cursor, feature flags)
# ---------------------------------------------------------------------------


def meta_get(key: str, default: str = "") -> str:
    row = _db().execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def meta_set(key: str, value: str) -> None:
    db = _db()
    db.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    db.commit()


def message_count() -> int:
    row = _db().execute("SELECT COUNT(*) AS n FROM messages").fetchone()
    return int(row["n"]) if row else 0
