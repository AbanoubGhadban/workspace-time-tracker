"""Tests for the DB layer (tasks, assignments, intervals)."""

import time
import pytest
from db import DB, AmbiguousTaskName


@pytest.fixture
def db(tmp_path):
    d = DB(path=tmp_path / "test.db")
    yield d
    d.close()


# ── Task CRUD ──────────────────────────────────────────────


class TestCreateTask:
    def test_returns_id(self, db):
        tid = db.create_task("coding")
        assert isinstance(tid, int) and tid > 0

    def test_increments_id(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        assert t2 > t1

    def test_custom_start_time(self, db):
        tid = db.create_task("coding", at="2026-04-06T09:00:00")
        task = db.get_task_by_name("coding")
        assert task["created_at"] == "2026-04-06T09:00:00"


class TestEndTask:
    def test_sets_ended_at(self, db):
        tid = db.create_task("coding")
        db.end_task(tid)
        # ended task should not appear as active
        assert db.get_task_by_name("coding") is None

    def test_custom_end_time(self, db):
        tid = db.create_task("coding")
        db.end_task(tid, at="2026-04-06T17:00:00")
        row = db._conn.execute(
            "SELECT ended_at FROM tasks WHERE id = ?", (tid,)
        ).fetchone()
        assert row["ended_at"] == "2026-04-06T17:00:00"


class TestRenameTask:
    def test_renames(self, db):
        tid = db.create_task("old")
        db.rename_task(tid, "new")
        assert db.get_task_by_name("new") is not None
        assert db.get_task_by_name("old") is None


class TestGetTaskByWorkspace:
    def test_returns_assigned_task(self, db):
        tid = db.create_task("coding")
        db.assign_task(tid, 0)
        task = db.get_task_by_workspace(0)
        assert task["name"] == "coding"

    def test_returns_none_for_empty_workspace(self, db):
        assert db.get_task_by_workspace(5) is None

    def test_ignores_ended_tasks(self, db):
        tid = db.create_task("done")
        db.assign_task(tid, 0)
        db.end_task(tid)
        assert db.get_task_by_workspace(0) is None


class TestGetTaskByName:
    def test_finds_active_task(self, db):
        db.create_task("coding")
        assert db.get_task_by_name("coding") is not None

    def test_ignores_ended_task(self, db):
        tid = db.create_task("coding")
        db.end_task(tid)
        assert db.get_task_by_name("coding") is None

    def test_returns_none_for_missing(self, db):
        assert db.get_task_by_name("nope") is None

    def test_raises_on_ambiguous_name(self, db):
        t1 = db.create_task("dup")
        t2 = db.create_task("dup")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)
        with pytest.raises(AmbiguousTaskName):
            db.get_task_by_name("dup")

    def test_not_ambiguous_when_one_ended(self, db):
        t1 = db.create_task("dup")
        t2 = db.create_task("dup")
        db.end_task(t1)
        # Only the active one matches
        assert db.get_task_by_name("dup")["id"] == t2


# ── Assignments ────────────────────────────────────────────


class TestAssignments:
    def test_assign_and_lookup(self, db):
        tid = db.create_task("a")
        db.assign_task(tid, 2)
        assert db.get_task_by_workspace(2)["id"] == tid

    def test_unique_workspace(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.assign_task(t1, 0)
        with pytest.raises(Exception):
            db.assign_task(t2, 0)

    def test_unassign(self, db):
        tid = db.create_task("a")
        db.assign_task(tid, 0)
        db.unassign_task(tid)
        assert db.get_task_by_workspace(0) is None

    def test_move_task(self, db):
        tid = db.create_task("a")
        db.assign_task(tid, 0)
        db.move_task(tid, 3)
        assert db.get_task_by_workspace(0) is None
        assert db.get_task_by_workspace(3)["id"] == tid


class TestSwapTasks:
    def test_swap_two_tasks(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)

        db.swap_tasks(0, 1)

        assert db.get_task_by_workspace(0)["name"] == "b"
        assert db.get_task_by_workspace(1)["name"] == "a"

    def test_swap_one_empty(self, db):
        tid = db.create_task("a")
        db.assign_task(tid, 0)

        db.swap_tasks(0, 1)

        assert db.get_task_by_workspace(0) is None
        assert db.get_task_by_workspace(1)["name"] == "a"

    def test_swap_both_empty(self, db):
        # should not raise
        db.swap_tasks(0, 1)


# ── Intervals ──────────────────────────────────────────────


class TestIntervalUniqueness:
    def test_partial_unique_index_blocks_duplicate_open(self, db):
        """The partial unique index on (task_id) WHERE end_time IS NULL must
        prevent any second open interval, even if the read-then-insert
        check is skipped (which open_interval avoids by using INSERT OR
        IGNORE). Verify by attempting raw insert."""
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        with pytest.raises(Exception):
            db._conn.execute(
                "INSERT INTO intervals (task_id, start_time) VALUES (?, ?)",
                (tid, "2026-04-06T10:05:00"),
            )

    def test_open_interval_idempotent(self, db):
        """Calling open_interval twice should leave exactly one open
        interval, with the original start_time preserved."""
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.open_interval(tid, at="2026-04-06T10:05:00")
        intervals = db.get_intervals(tid)
        assert len(intervals) == 1
        assert intervals[0]["start_time"] == "2026-04-06T10:00:00"


class TestIntervals:
    def test_open_and_close(self, db):
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        intervals = db.get_intervals(tid)
        assert len(intervals) == 1
        assert intervals[0]["start_time"] == "2026-04-06T10:00:00"
        assert intervals[0]["end_time"] == "2026-04-06T11:00:00"

    def test_multiple_intervals(self, db):
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")
        db.open_interval(tid, at="2026-04-06T13:00:00")
        db.close_interval(tid, at="2026-04-06T14:00:00")

        assert len(db.get_intervals(tid)) == 2

    def test_duplicate_open_ignored(self, db):
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.open_interval(tid, at="2026-04-06T10:05:00")  # should be ignored

        intervals = db.get_intervals(tid)
        assert len(intervals) == 1
        assert intervals[0]["start_time"] == "2026-04-06T10:00:00"

    def test_close_only_affects_open(self, db):
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")
        db.open_interval(tid, at="2026-04-06T13:00:00")
        db.close_interval(tid, at="2026-04-06T14:00:00")

        intervals = db.get_intervals(tid)
        assert intervals[0]["end_time"] == "2026-04-06T11:00:00"
        assert intervals[1]["end_time"] == "2026-04-06T14:00:00"

    def test_close_all_intervals(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.open_interval(t1)
        db.open_interval(t2)

        db.close_all_intervals()

        for tid in (t1, t2):
            for i in db.get_intervals(tid):
                assert i["end_time"] is not None


class TestTotalSeconds:
    def test_closed_interval(self, db):
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        total = db.get_task_total_seconds(tid)
        assert total == 3600

    def test_multiple_intervals_sum(self, db):
        tid = db.create_task("a")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")  # 1h
        db.open_interval(tid, at="2026-04-06T13:00:00")
        db.close_interval(tid, at="2026-04-06T13:30:00")  # 30m

        total = db.get_task_total_seconds(tid)
        assert total == 5400  # 1.5h

    def test_no_intervals(self, db):
        tid = db.create_task("a")
        assert db.get_task_total_seconds(tid) == 0


class TestGetActiveTasks:
    def test_returns_active_with_totals(self, db):
        tid = db.create_task("coding")
        db.assign_task(tid, 0)
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        tasks = db.get_active_tasks()
        assert len(tasks) == 1
        assert tasks[0]["name"] == "coding"
        assert tasks[0]["workspace_index"] == 0
        assert tasks[0]["total_seconds"] == 3600

    def test_excludes_ended_tasks(self, db):
        tid = db.create_task("done")
        db.assign_task(tid, 0)
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")
        db.end_task(tid)

        assert len(db.get_active_tasks()) == 0

    def test_ordered_by_workspace(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.assign_task(t1, 2)
        db.assign_task(t2, 0)
        db.open_interval(t1, at="2026-04-06T10:00:00")
        db.close_interval(t1, at="2026-04-06T11:00:00")
        db.open_interval(t2, at="2026-04-06T10:00:00")
        db.close_interval(t2, at="2026-04-06T11:00:00")

        tasks = db.get_active_tasks()
        assert tasks[0]["workspace_index"] == 0
        assert tasks[1]["workspace_index"] == 2


class TestGetTasksWithTime:
    def test_returns_tasks_sorted_by_time_desc(self, db):
        t1 = db.create_task("short")
        t2 = db.create_task("long")
        db.open_interval(t1, at="2026-04-06T10:00:00")
        db.close_interval(t1, at="2026-04-06T10:30:00")  # 30m
        db.open_interval(t2, at="2026-04-06T10:00:00")
        db.close_interval(t2, at="2026-04-06T12:00:00")  # 2h

        tasks = db.get_tasks_with_time()
        assert tasks[0]["name"] == "long"
        assert tasks[1]["name"] == "short"

    def test_excludes_zero_time_tasks(self, db):
        db.create_task("no-intervals")
        assert len(db.get_tasks_with_time()) == 0

    def test_since_filter(self, db):
        tid = db.create_task("old")
        db.open_interval(tid, at="2026-04-05T10:00:00")
        db.close_interval(tid, at="2026-04-05T11:00:00")

        tasks = db.get_tasks_with_time(since="2026-04-06T00:00:00")
        assert len(tasks) == 0

    def test_midnight_crossing_interval_clamped(self, db):
        """An interval from 23:00 to 02:00 next day should contribute its
        post-midnight portion (2h) to today's report, not all 3h, and not 0h."""
        tid = db.create_task("late")
        db.open_interval(tid, at="2026-04-05T23:00:00")
        db.close_interval(tid, at="2026-04-06T02:00:00")

        tasks = db.get_tasks_with_time(since="2026-04-06T00:00:00")
        assert len(tasks) == 1
        assert tasks[0]["total_seconds"] == 7200  # 2 hours, not 3


class TestGetAllIntervals:
    def test_includes_task_name(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        intervals = db.get_all_intervals()
        assert intervals[0]["task_name"] == "coding"

    def test_since_filter(self, db):
        tid = db.create_task("old")
        db.open_interval(tid, at="2026-04-05T10:00:00")
        db.close_interval(tid, at="2026-04-05T11:00:00")

        assert len(db.get_all_intervals(since="2026-04-06T00:00:00")) == 0
        assert len(db.get_all_intervals(since="2026-04-05T00:00:00")) == 1

    def test_includes_midnight_crossing(self, db):
        """An interval that starts before `since` but ends after it must be
        included so the timeline is complete."""
        tid = db.create_task("late")
        db.open_interval(tid, at="2026-04-05T23:00:00")
        db.close_interval(tid, at="2026-04-06T02:00:00")

        intervals = db.get_all_intervals(since="2026-04-06T00:00:00")
        assert len(intervals) == 1


class TestTransaction:
    def test_rollback_on_error(self, db):
        try:
            with db.transaction():
                db.create_task("a")
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        assert db.get_task_by_name("a") is None

    def test_commit_on_success(self, db):
        with db.transaction():
            db.create_task("a")
        assert db.get_task_by_name("a") is not None


class TestOpenIntervalToday:
    """Regression for the datetime('now','localtime') text-format mismatch.

    Previously the runtime "now" was emitted as 'YYYY-MM-DD HH:MM:SS' (with a
    space), while `since` is 'YYYY-MM-DDT00:00:00' (with a T). Same-day text
    comparison treated the space as less-than T, so any open interval that
    started today disappeared from today's report. Use a tiny since window to
    catch the mismatch deterministically without relying on wall-clock date.
    """

    def test_open_interval_appears_in_get_tasks_with_time(self, db):
        from datetime import datetime as _dt, timedelta as _td
        tid = db.create_task("active")
        start = _dt.now() - _td(minutes=10)
        db.open_interval(tid, at=start.isoformat(timespec="seconds"))

        since = (_dt.now() - _td(hours=1)).isoformat(timespec="seconds")
        tasks = db.get_tasks_with_time(since=since)
        assert len(tasks) == 1
        assert tasks[0]["name"] == "active"
        assert tasks[0]["total_seconds"] > 0

    def test_open_interval_appears_in_get_all_intervals(self, db):
        from datetime import datetime as _dt, timedelta as _td
        tid = db.create_task("active")
        start = _dt.now() - _td(minutes=10)
        db.open_interval(tid, at=start.isoformat(timespec="seconds"))

        since = (_dt.now() - _td(hours=1)).isoformat(timespec="seconds")
        intervals = db.get_all_intervals(since=since)
        assert len(intervals) == 1


class TestMigration:
    """Existing DBs may have multiple open intervals per task from before the
    partial unique index existed. DB() must clean those up rather than crash.
    """

    def test_pre_existing_duplicate_open_intervals_are_healed(self, tmp_path):
        path = tmp_path / "legacy.db"
        # Create a DB without the unique index, insert duplicate open
        # intervals, then close and reopen via DB() (which must migrate).
        import sqlite3
        conn = sqlite3.connect(str(path))
        conn.executescript(
            "CREATE TABLE tasks (id INTEGER PRIMARY KEY, name TEXT, "
            "  created_at TEXT, ended_at TEXT);"
            "CREATE TABLE intervals (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "  task_id INTEGER, start_time TEXT, end_time TEXT);"
        )
        conn.execute("INSERT INTO tasks VALUES (1, 'legacy', '2026-04-06T10:00:00', NULL)")
        conn.execute(
            "INSERT INTO intervals (task_id, start_time, end_time) "
            "VALUES (1, '2026-04-06T10:00:00', NULL)"
        )
        conn.execute(
            "INSERT INTO intervals (task_id, start_time, end_time) "
            "VALUES (1, '2026-04-06T10:30:00', NULL)"
        )
        conn.execute(
            "INSERT INTO intervals (task_id, start_time, end_time) "
            "VALUES (1, '2026-04-06T11:00:00', NULL)"
        )
        conn.commit()
        conn.close()

        # Should not raise — migration heals duplicates first
        d = DB(path=path)
        try:
            # Exactly one open interval remains: the earliest one. The
            # duplicates are removed outright, since the earliest interval
            # has been open continuously and already covers their span.
            open_count = d._conn.execute(
                "SELECT COUNT(*) AS c FROM intervals WHERE end_time IS NULL"
            ).fetchone()["c"]
            assert open_count == 1
            # Only the earliest survives — the duplicates are deleted, not
            # closed (closing them would double-count time inside the
            # earliest interval's span).
            rows = d._conn.execute(
                "SELECT start_time, end_time FROM intervals ORDER BY start_time"
            ).fetchall()
            assert len(rows) == 1
            assert rows[0]["start_time"] == "2026-04-06T10:00:00"
            assert rows[0]["end_time"] is None
        finally:
            d.close()

    def test_migration_does_not_touch_clean_db(self, tmp_path):
        """Running migration on a DB with no duplicate open intervals is a no-op."""
        d = DB(path=tmp_path / "clean.db")
        tid = d.create_task("a")
        d.open_interval(tid, at="2026-04-06T10:00:00")
        d.close_interval(tid, at="2026-04-06T11:00:00")
        d.open_interval(tid, at="2026-04-06T12:00:00")
        d.close()

        # Reopen — migration runs again
        d = DB(path=tmp_path / "clean.db")
        try:
            count = d._conn.execute(
                "SELECT COUNT(*) AS c FROM intervals"
            ).fetchone()["c"]
            assert count == 2  # closed + open, both preserved
        finally:
            d.close()


class TestNegativeWorkspaceSafety:
    def test_swap_does_not_collide_with_negative_index(self, db):
        """Even if an assignment for ws=-1 existed (e.g. legacy data),
        swap_tasks should not corrupt it because it now uses a sentinel
        far below any real or pathological workspace index."""
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        t3 = db.create_task("c")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)
        db.assign_task(t3, -1)  # pathological pre-existing assignment

        db.swap_tasks(0, 1)

        # Pre-existing -1 assignment should be untouched
        assert db.get_task_by_workspace(-1)["id"] == t3
        assert db.get_task_by_workspace(0)["name"] == "b"
        assert db.get_task_by_workspace(1)["name"] == "a"
