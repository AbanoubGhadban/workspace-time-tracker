"""SQLite storage for tasks, workspace assignments, and time intervals."""

import sqlite3
from datetime import datetime
from pathlib import Path

DB_DIR = Path.home() / ".local" / "share" / "workspace-tracker"
DB_PATH = DB_DIR / "tracker.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS assignments (
    task_id INTEGER PRIMARY KEY REFERENCES tasks(id),
    workspace_index INTEGER NOT NULL UNIQUE,
    assigned_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS intervals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    start_time TEXT NOT NULL,
    end_time TEXT
);
"""


class DB:
    def __init__(self, path=None):
        p = Path(path) if path else DB_PATH
        p.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(p))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)

    # ── Tasks ──────────────────────────────────────────────

    def create_task(self, name, at=None):
        cur = self._conn.execute(
            "INSERT INTO tasks (name, created_at) VALUES (?, ?)",
            (name, at or _now()),
        )
        self._conn.commit()
        return cur.lastrowid

    def end_task(self, task_id, at=None):
        self._conn.execute(
            "UPDATE tasks SET ended_at = ? WHERE id = ?", (at or _now(), task_id)
        )
        self._conn.commit()

    def rename_task(self, task_id, new_name):
        self._conn.execute(
            "UPDATE tasks SET name = ? WHERE id = ?", (new_name, task_id)
        )
        self._conn.commit()

    def get_task_by_workspace(self, ws_index):
        return self._conn.execute(
            "SELECT t.* FROM tasks t "
            "JOIN assignments a ON a.task_id = t.id "
            "WHERE a.workspace_index = ? AND t.ended_at IS NULL",
            (ws_index,),
        ).fetchone()

    def get_task_by_name(self, name):
        return self._conn.execute(
            "SELECT * FROM tasks WHERE name = ? AND ended_at IS NULL", (name,)
        ).fetchone()

    def get_active_tasks(self):
        return self._conn.execute(
            "SELECT t.id, t.name, t.created_at, a.workspace_index, "
            "  COALESCE(SUM("
            "    CAST((julianday(COALESCE(i.end_time, datetime('now','localtime')))"
            "          - julianday(i.start_time)) * 86400 AS INTEGER)"
            "  ), 0) AS total_seconds "
            "FROM tasks t "
            "JOIN assignments a ON a.task_id = t.id "
            "LEFT JOIN intervals i ON i.task_id = t.id "
            "WHERE t.ended_at IS NULL "
            "GROUP BY t.id "
            "ORDER BY a.workspace_index",
        ).fetchall()

    def get_task_total_seconds(self, task_id):
        row = self._conn.execute(
            "SELECT COALESCE(SUM("
            "  CAST((julianday(COALESCE(end_time, datetime('now','localtime')))"
            "        - julianday(start_time)) * 86400 AS INTEGER)"
            "), 0) AS total FROM intervals WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        return row["total"]

    # ── Assignments ────────────────────────────────────────

    def assign_task(self, task_id, ws_index):
        self._conn.execute(
            "INSERT INTO assignments (task_id, workspace_index, assigned_at) "
            "VALUES (?, ?, ?)",
            (task_id, ws_index, _now()),
        )
        self._conn.commit()

    def unassign_task(self, task_id):
        self._conn.execute(
            "DELETE FROM assignments WHERE task_id = ?", (task_id,)
        )
        self._conn.commit()

    def move_task(self, task_id, new_ws):
        self._conn.execute(
            "UPDATE assignments SET workspace_index = ? WHERE task_id = ?",
            (new_ws, task_id),
        )
        self._conn.commit()

    def swap_tasks(self, ws1, ws2):
        t1 = self.get_task_by_workspace(ws1)
        t2 = self.get_task_by_workspace(ws2)
        if t1:
            self._conn.execute(
                "UPDATE assignments SET workspace_index = -1 WHERE task_id = ?",
                (t1["id"],),
            )
        if t2:
            self._conn.execute(
                "UPDATE assignments SET workspace_index = ? WHERE task_id = ?",
                (ws1, t2["id"]),
            )
        if t1:
            self._conn.execute(
                "UPDATE assignments SET workspace_index = ? WHERE task_id = ?",
                (ws2, t1["id"]),
            )
        self._conn.commit()

    # ── Intervals ──────────────────────────────────────────

    def open_interval(self, task_id, at=None):
        already = self._conn.execute(
            "SELECT 1 FROM intervals WHERE task_id = ? AND end_time IS NULL",
            (task_id,),
        ).fetchone()
        if already:
            return
        self._conn.execute(
            "INSERT INTO intervals (task_id, start_time) VALUES (?, ?)",
            (task_id, at or _now()),
        )
        self._conn.commit()

    def close_interval(self, task_id, at=None):
        self._conn.execute(
            "UPDATE intervals SET end_time = ? "
            "WHERE task_id = ? AND end_time IS NULL",
            (at or _now(), task_id),
        )
        self._conn.commit()

    def close_all_intervals(self):
        self._conn.execute(
            "UPDATE intervals SET end_time = ? WHERE end_time IS NULL", (_now(),)
        )
        self._conn.commit()

    def get_intervals(self, task_id):
        return self._conn.execute(
            "SELECT * FROM intervals WHERE task_id = ? ORDER BY start_time",
            (task_id,),
        ).fetchall()

    def get_all_intervals(self, since=None):
        if since:
            return self._conn.execute(
                "SELECT i.*, t.name AS task_name FROM intervals i "
                "JOIN tasks t ON t.id = i.task_id "
                "WHERE i.start_time >= ? ORDER BY i.start_time",
                (since,),
            ).fetchall()
        return self._conn.execute(
            "SELECT i.*, t.name AS task_name FROM intervals i "
            "JOIN tasks t ON t.id = i.task_id ORDER BY i.start_time",
        ).fetchall()

    def get_tasks_with_time(self, since=None):
        q = (
            "SELECT t.id, t.name, t.created_at, t.ended_at, "
            "  COALESCE(SUM("
            "    CAST((julianday(COALESCE(i.end_time, datetime('now','localtime')))"
            "          - julianday(i.start_time)) * 86400 AS INTEGER)"
            "  ), 0) AS total_seconds "
            "FROM tasks t "
            "LEFT JOIN intervals i ON i.task_id = t.id"
        )
        params = []
        if since:
            q += " WHERE i.start_time >= ?"
            params.append(since)
        q += " GROUP BY t.id HAVING total_seconds > 0 ORDER BY total_seconds DESC"
        return self._conn.execute(q, params).fetchall()

    def close(self):
        self._conn.close()


def _now():
    return datetime.now().isoformat(timespec="seconds")
