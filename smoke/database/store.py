"""SQLite-backed persistence for SMOKE.

One short-lived connection per operation keeps the store safe to call from
both the Qt main thread and assistant worker threads.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from smoke.config import DATA_DIR, DATABASE_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row_to_task(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "done": bool(row["done"]),
        "created_at": row["created_at"] or "",
    }


def _row_to_note(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "body": str(row["body"]),
        "created_at": row["created_at"] or "",
    }


def _row_to_message(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "role": str(row["role"]),
        "content": str(row["content"]),
        "source": row["source"] or "",
        "created_at": row["created_at"] or "",
    }


class Store:
    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(DATABASE_PATH), timeout=5.0)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)")}
            if "created_at" not in columns:
                conn.execute("ALTER TABLE tasks ADD COLUMN created_at TEXT")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    # ------------------------------------------------------------------ tasks
    def add_task(self, title: str) -> dict:
        clean = " ".join(str(title).split()).strip()
        if not clean:
            raise ValueError("Task title cannot be empty.")
        clean = clean[:300]
        now = _now()
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "INSERT INTO tasks (title, done, created_at) VALUES (?, 0, ?)",
                (clean, now),
            )
            conn.commit()
            task_id = int(cursor.lastrowid)
        return {"id": task_id, "title": clean, "done": False, "created_at": now}

    def get_task(self, task_id: int) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id, title, done, created_at FROM tasks WHERE id = ?",
                (int(task_id),),
            ).fetchone()
        return _row_to_task(row) if row else None

    def list_tasks(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, title, done, created_at FROM tasks ORDER BY done ASC, id DESC"
            ).fetchall()
        return [_row_to_task(row) for row in rows]

    def toggle_task(self, task_id: int) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id, title, done, created_at FROM tasks WHERE id = ?",
                (int(task_id),),
            ).fetchone()
            if row is None:
                return None
            new_done = 0 if row["done"] else 1
            conn.execute("UPDATE tasks SET done = ? WHERE id = ?", (new_done, int(task_id)))
            conn.commit()
        return {
            "id": int(row["id"]),
            "title": str(row["title"]),
            "done": bool(new_done),
            "created_at": row["created_at"] or "",
        }

    def set_task_done(self, task_id: int, done: bool) -> dict | None:
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "UPDATE tasks SET done = ? WHERE id = ?",
                (1 if done else 0, int(task_id)),
            )
            conn.commit()
            if cursor.rowcount == 0:
                return None
        return self.get_task(task_id)

    def delete_task(self, task_id: int) -> bool:
        with closing(self._connect()) as conn:
            cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (int(task_id),))
            conn.commit()
            return cursor.rowcount > 0

    def clear_completed(self) -> int:
        with closing(self._connect()) as conn:
            cursor = conn.execute("DELETE FROM tasks WHERE done = 1")
            conn.commit()
            return int(cursor.rowcount)

    # ------------------------------------------------------------------ notes
    def add_note(self, title: str, body: str = "") -> dict:
        title = " ".join(str(title or "").split()).strip()
        body = str(body or "").strip()
        if not title and not body:
            raise ValueError("A note needs a title or some text.")
        if not title:
            first_line = body.splitlines()[0].strip()
            words = first_line.split()
            title = " ".join(words[:7])
            if len(words) > 7 or len(title) > 60:
                title = title[:57].rstrip() + "..."
        title = title[:160]
        body = body[:8000]
        now = _now()
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "INSERT INTO notes (title, body, created_at) VALUES (?, ?, ?)",
                (title, body, now),
            )
            conn.commit()
            note_id = int(cursor.lastrowid)
        return {"id": note_id, "title": title, "body": body, "created_at": now}

    def list_notes(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, title, body, created_at FROM notes ORDER BY id DESC"
            ).fetchall()
        return [_row_to_note(row) for row in rows]

    def delete_note(self, note_id: int) -> bool:
        with closing(self._connect()) as conn:
            cursor = conn.execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
            conn.commit()
            return cursor.rowcount > 0

    # --------------------------------------------------------------- messages
    def add_message(self, role: str, content: str, source: str = "") -> dict:
        role = "assistant" if role not in {"user", "assistant"} else role
        content = str(content)
        source = str(source or "")
        now = _now()
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "INSERT INTO messages (role, content, source, created_at) VALUES (?, ?, ?, ?)",
                (role, content, source, now),
            )
            conn.commit()
            message_id = int(cursor.lastrowid)
        return {
            "id": message_id,
            "role": role,
            "content": content,
            "source": source,
            "created_at": now,
        }

    def list_messages(self, limit: int = 80) -> list[dict]:
        limit = max(1, int(limit))
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT id, role, content, source, created_at FROM (
                    SELECT id, role, content, source, created_at
                    FROM messages ORDER BY id DESC LIMIT ?
                ) ORDER BY id ASC
                """,
                (limit,),
            ).fetchall()
        return [_row_to_message(row) for row in rows]

    def clear_messages(self) -> int:
        with closing(self._connect()) as conn:
            cursor = conn.execute("DELETE FROM messages")
            conn.commit()
            return int(cursor.rowcount)

    # ------------------------------------------------------------ maintenance
    def maintain(self) -> bool:
        """Lightweight SQLite self-care (query planner stats + cache flush)."""
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA optimize")
            conn.commit()
        return True

    # ------------------------------------------------------------------ stats
    def stats(self) -> dict:
        with closing(self._connect()) as conn:
            tasks = conn.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(done), 0) AS done FROM tasks"
            ).fetchone()
            notes = conn.execute("SELECT COUNT(*) AS total FROM notes").fetchone()
        total = int(tasks["total"])
        done = int(tasks["done"])
        return {
            "tasks_total": total,
            "tasks_open": total - done,
            "tasks_done": done,
            "notes_total": int(notes["total"]),
        }


# Backwards-compatible name used by the original starter.
TaskStore = Store
