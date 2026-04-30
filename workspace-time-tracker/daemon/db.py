"""SQLite storage for tasks, workspace assignments, and time intervals."""

import sqlite3
from contextlib import contextmanager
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

# Heal any pre-existing duplicate open intervals before creating the
# partial unique index. An older daemon crash or concurrent CLI write
# could have left more than one open interval per task. The earliest
# open interval has been ticking the whole time, so its [start_time, now]
# span already accounts for every later duplicate's period — we delete
# the duplicates outright. Closing them at their successors would
# double-count time inside the earliest interval's span.
MIGRATE_DUPLICATE_OPEN_INTERVALS = """
WITH ranked AS (
    SELECT id,
           ROW_NUMBER() OVER (
               PARTITION BY task_id ORDER BY start_time, id
           ) AS rn
    FROM intervals
    WHERE end_time IS NULL
)
DELETE FROM intervals
WHERE id IN (SELECT id FROM ranked WHERE rn > 1);
"""

CREATE_OPEN_INTERVAL_INDEX = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_open_per_task
    ON intervals(task_id) WHERE end_time IS NULL;
"""


class AmbiguousTaskName(Exception):
    """Raised when a name matches multiple active tasks."""


class DB:
    def __init__(self, path=None):
        p = Path(path) if path else DB_PATH
        p.parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None puts sqlite3 into autocommit mode; we control
        # transactions explicitly via the `transaction()` context manager.
        self._conn = sqlite3.connect(str(p), isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        # Heal duplicates left by older versions, then enforce the uniqueness
        # invariant going forward.
        self._conn.executescript(MIGRATE_DUPLICATE_OPEN_INTERVALS)
        self._conn.executescript(CREATE_OPEN_INTERVAL_INDEX)

    @contextmanager
    def transaction(self):
        """Run a block atomically. Uses BEGIN IMMEDIATE to take the write lock
        up-front, so concurrent CLI/daemon writers serialize cleanly."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        else:
            self._conn.execute("COMMIT")

    # ── Tasks ──────────────────────────────────────────────

    def create_task(self, name, at=None):
        cur = self._conn.execute(
            "INSERT INTO tasks (name, created_at) VALUES (?, ?)",
            (name, at or _now()),
        )
        return cur.lastrowid

    def end_task(self, task_id, at=None):
        self._conn.execute(
            "UPDATE tasks SET ended_at = ? WHERE id = ?", (at or _now(), task_id)
        )

    def rename_task(self, task_id, new_name):
        self._conn.execute(
            "UPDATE tasks SET name = ? WHERE id = ?", (new_name, task_id)
        )

    def get_task_by_workspace(self, ws_index):
        return self._conn.execute(
            "SELECT t.* FROM tasks t "
            "JOIN assignments a ON a.task_id = t.id "
            "WHERE a.workspace_index = ? AND t.ended_at IS NULL",
            (ws_index,),
        ).fetchone()

    def get_task_by_name(self, name):
        rows = self._conn.execute(
            "SELECT * FROM tasks WHERE name = ? AND ended_at IS NULL", (name,)
        ).fetchall()
        if len(rows) > 1:
            raise AmbiguousTaskName(
                f"Multiple active tasks named '{name}'. Use --ws to disambiguate."
            )
        return rows[0] if rows else None

    def get_active_tasks(self):
        return self._conn.execute(
            "SELECT t.id, t.name, t.created_at, a.workspace_index, "
            "  COALESCE(SUM("
            "    CAST((julianday(COALESCE(i.end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')))"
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
            "  CAST((julianday(COALESCE(end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')))"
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

    def unassign_task(self, task_id):
        self._conn.execute(
            "DELETE FROM assignments WHERE task_id = ?", (task_id,)
        )

    def move_task(self, task_id, new_ws):
        self._conn.execute(
            "UPDATE assignments SET workspace_index = ? WHERE task_id = ?",
            (new_ws, task_id),
        )

    def swap_tasks(self, ws1, ws2):
        # Use a sentinel value that cannot collide with any real workspace
        # (real indices are non-negative, validated at the CLI layer).
        SENTINEL = -10**9
        t1 = self.get_task_by_workspace(ws1)
        t2 = self.get_task_by_workspace(ws2)
        if t1:
            self._conn.execute(
                "UPDATE assignments SET workspace_index = ? WHERE task_id = ?",
                (SENTINEL, t1["id"]),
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

    # ── Intervals ──────────────────────────────────────────

    def open_interval(self, task_id, at=None):
        # The unique partial index on (task_id) WHERE end_time IS NULL means
        # at most one open interval per task. INSERT OR IGNORE makes the
        # call idempotent under concurrent writers.
        self._conn.execute(
            "INSERT OR IGNORE INTO intervals (task_id, start_time) "
            "VALUES (?, ?)",
            (task_id, at or _now()),
        )

    def close_interval(self, task_id, at=None):
        self._conn.execute(
            "UPDATE intervals SET end_time = ? "
            "WHERE task_id = ? AND end_time IS NULL",
            (at or _now(), task_id),
        )

    def close_all_intervals(self):
        self._conn.execute(
            "UPDATE intervals SET end_time = ? WHERE end_time IS NULL", (_now(),)
        )

    def get_intervals(self, task_id, since=None):
        if since:
            return self._conn.execute(
                "SELECT * FROM intervals "
                "WHERE task_id = ? "
                "  AND COALESCE(end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')) > ? "
                "ORDER BY start_time",
                (task_id, since),
            ).fetchall()
        return self._conn.execute(
            "SELECT * FROM intervals WHERE task_id = ? ORDER BY start_time",
            (task_id,),
        ).fetchall()

    def get_all_intervals(self, since=None):
        # Include intervals that started before `since` but ended after it
        # (i.e. crossed the boundary), so reports across day rollover are correct.
        if since:
            return self._conn.execute(
                "SELECT i.*, t.name AS task_name FROM intervals i "
                "JOIN tasks t ON t.id = i.task_id "
                "WHERE COALESCE(i.end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')) > ? "
                "ORDER BY i.start_time",
                (since,),
            ).fetchall()
        return self._conn.execute(
            "SELECT i.*, t.name AS task_name FROM intervals i "
            "JOIN tasks t ON t.id = i.task_id ORDER BY i.start_time",
        ).fetchall()

    def get_tasks_with_time(self, since=None):
        # When `since` is given, clamp each interval's effective start to `since`
        # so a midnight-crossing interval contributes only its post-midnight part.
        if since:
            q = (
                "SELECT t.id, t.name, t.created_at, t.ended_at, "
                "  COALESCE(SUM("
                "    CAST(("
                "      julianday(COALESCE(i.end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')))"
                "      - julianday(MAX(i.start_time, ?))"
                "    ) * 86400 AS INTEGER)"
                "  ), 0) AS total_seconds "
                "FROM tasks t "
                "LEFT JOIN intervals i ON i.task_id = t.id "
                "  AND COALESCE(i.end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')) > ? "
                "GROUP BY t.id HAVING total_seconds > 0 "
                "ORDER BY total_seconds DESC"
            )
            params = (since, since)
        else:
            q = (
                "SELECT t.id, t.name, t.created_at, t.ended_at, "
                "  COALESCE(SUM("
                "    CAST((julianday(COALESCE(i.end_time, strftime('%Y-%m-%dT%H:%M:%S','now','localtime')))"
                "          - julianday(i.start_time)) * 86400 AS INTEGER)"
                "  ), 0) AS total_seconds "
                "FROM tasks t "
                "LEFT JOIN intervals i ON i.task_id = t.id "
                "GROUP BY t.id HAVING total_seconds > 0 "
                "ORDER BY total_seconds DESC"
            )
            params = ()
        return self._conn.execute(q, params).fetchall()

    def close(self):
        self._conn.close()


def _now():
    return datetime.now().isoformat(timespec="seconds")
