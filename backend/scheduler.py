"""Built-in cron scheduler — daily tasks live inside Ruhit 2 itself.

This is what makes "Jarvis" and "Ruhit 2" one entity: there is no second
process with its own task list. Tasks are stored in the same SQLite database
and executed by the same model router / tool loop.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import traceback
import uuid
from typing import Any, Callable, Dict, List, Optional

try:
    from croniter import croniter
except ImportError:  # pragma: no cover - croniter is a soft dependency
    croniter = None

from config import settings


def _db() -> sqlite3.Connection:
    from memory import _db as memory_db

    db = memory_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id         TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            prompt     TEXT NOT NULL,
            cron       TEXT NOT NULL,
            enabled    INTEGER NOT NULL DEFAULT 1,
            last_run   REAL DEFAULT 0,
            last_status TEXT DEFAULT '',
            last_result TEXT DEFAULT '',
            created    REAL NOT NULL
        );
        """
    )
    db.commit()
    return db


def next_run(cron: str, after: float | None = None) -> float:
    if croniter is None:
        return 0.0
    base = after or time.time()
    try:
        return float(croniter(cron, base).get_next())
    except Exception:
        return 0.0


def add_task(name: str, prompt: str, cron: str, enabled: bool = True) -> str:
    db = _db()
    task_id = uuid.uuid4().hex[:12]
    db.execute(
        "INSERT INTO tasks (id, name, prompt, cron, enabled, created)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (task_id, name, prompt, cron, 1 if enabled else 0, time.time()),
    )
    db.commit()
    return task_id


def list_tasks() -> List[Dict[str, Any]]:
    rows = _db().execute(
        "SELECT id, name, prompt, cron, enabled, last_run, last_status, last_result"
        " FROM tasks ORDER BY created"
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["enabled"] = bool(item["enabled"])
        item["next_run"] = next_run(item["cron"]).__round__(0) if item["enabled"] else 0
        out.append(item)
    return out


def update_task(task_id: str, **fields: Any) -> bool:
    allowed = {"name", "prompt", "cron", "enabled"}
    pairs = {k: v for k, v in fields.items() if k in allowed}
    if not pairs:
        return False
    sets = ", ".join(f"{k} = ?" for k in pairs)
    values = [int(v) if k == "enabled" else v for k, v in pairs.items()]
    db = _db()
    cur = db.execute(f"UPDATE tasks SET {sets} WHERE id = ?", (*values, task_id))
    db.commit()
    return cur.rowcount > 0


def delete_task(task_id: str) -> bool:
    db = _db()
    cur = db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    db.commit()
    return cur.rowcount > 0


def _record_run(task_id: str, status: str, result: str) -> None:
    db = _db()
    db.execute(
        "UPDATE tasks SET last_run = ?, last_status = ?, last_result = ? WHERE id = ?",
        (time.time(), status, result[:2000], task_id),
    )
    db.commit()


class SchedulerLoop:
    """Polls every 30 s and runs any task whose cron expression fired."""

    def __init__(self, runner: Callable[[str, str], str], poll_seconds: int = 30) -> None:
        self._runner = runner
        self._poll = poll_seconds
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_fire: Dict[str, float] = {}

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="ruhit2-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        # Give the app a moment to finish starting before the first check.
        time.sleep(5)
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the scheduler must never die
                traceback.print_exc()
            self._stop.wait(self._poll)

    def tick(self) -> None:
        if croniter is None:
            return
        now = time.time()
        for task in list_tasks():
            if not task["enabled"]:
                continue
            last_due = self._last_fire.get(task["id"], 0.0)
            try:
                nxt = float(croniter(task["cron"], last_due or (now - 60)).get_next())
            except Exception:
                continue
            if last_due and nxt <= now:
                self._last_fire[task["id"]] = now
                self._run(task)
            elif not last_due:
                # Seed the cursor without firing on startup.
                self._last_fire[task["id"]] = now

    def _run(self, task: Dict[str, Any]) -> None:
        print(f"[scheduler] running task {task['name']!r}")
        try:
            result = self._runner(task["prompt"], f"scheduled-{task['id']}")
            _record_run(task["id"], "ok", result or "")
            print(f"[scheduler] {task['name']!r} ok ({len(result or '')} chars)")
        except Exception as exc:  # noqa: BLE001
            _record_run(task["id"], "error", f"{type(exc).__name__}: {exc}")
            print(f"[scheduler] {task['name']!r} failed: {exc}")


def seed_default_tasks() -> None:
    """Create the daily jobs once, so a fresh install still has them."""
    db = _db()
    count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    if count:
        return
    add_task(
        "Morning briefing",
        "Search the web for today's most important news about AI, technology and "
        "world affairs. Summarise the five most important stories with key facts.",
        "0 9 * * *",
    )
    add_task(
        "Desktop tidy report",
        "Check the Desktop and Downloads folders for new or unsorted files. "
        "Write a short report of what needs organising to "
        "C:/Users/Asus/Desktop/Ruhit2-Tidy-Report.md",
        "0 18 * * *",
    )
    add_task(
        "Weekly code review",
        "Review the past week of changes in C:/Users/Asus/Desktop/deepseek/ruhit2 "
        "for bugs and code quality issues. Write findings to "
        "C:/Users/Asus/Desktop/Ruhit2-Code-Review.md",
        "0 10 * * 1",
    )
    print("[scheduler] seeded 3 default tasks")
