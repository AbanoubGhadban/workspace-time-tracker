"""Tests for the daemon's workspace-switch handler.

These exercise the real `handle_switch` function from listener.py — not a
duplicate copy — so regressions in the production logic surface here.
"""

import pytest
from db import DB
from listener import handle_switch


@pytest.fixture
def db(tmp_path):
    d = DB(path=tmp_path / "test.db")
    yield d
    d.close()


class TestHandleSwitch:
    def test_closes_old_opens_new(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)
        db.open_interval(t1)

        handle_switch(db, 0, 1)

        assert db.get_intervals(t1)[0]["end_time"] is not None
        i_b = db.get_intervals(t2)
        assert len(i_b) == 1 and i_b[0]["end_time"] is None

    def test_switch_to_empty_workspace(self, db):
        t1 = db.create_task("a")
        db.assign_task(t1, 0)
        db.open_interval(t1)

        handle_switch(db, 0, 1)

        assert db.get_intervals(t1)[0]["end_time"] is not None

    def test_switch_from_empty_workspace(self, db):
        t2 = db.create_task("b")
        db.assign_task(t2, 1)

        handle_switch(db, 0, 1)

        i = db.get_intervals(t2)
        assert len(i) == 1 and i[0]["end_time"] is None

    def test_rapid_switches(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        t3 = db.create_task("c")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)
        db.assign_task(t3, 2)
        db.open_interval(t1)

        handle_switch(db, 0, 1)
        handle_switch(db, 1, 2)
        handle_switch(db, 2, 0)

        # t1 has 2 intervals (initial closed, reopened on return)
        assert len(db.get_intervals(t1)) == 2
        # t2 and t3 each have one closed interval
        for tid in (t2, t3):
            iv = db.get_intervals(tid)
            assert len(iv) == 1 and iv[0]["end_time"] is not None

    def test_both_workspaces_empty(self, db):
        # No-op, must not raise
        handle_switch(db, 0, 1)

    def test_uses_provided_timestamp(self, db):
        t1 = db.create_task("a")
        db.assign_task(t1, 0)

        handle_switch(db, -1, 0, at="2026-04-06T10:00:00")

        intervals = db.get_intervals(t1)
        assert intervals[0]["start_time"] == "2026-04-06T10:00:00"

    def test_returns_new_task_or_none(self, db):
        t1 = db.create_task("a")
        db.assign_task(t1, 0)

        result = handle_switch(db, -1, 0)
        assert result["name"] == "a"

        result = handle_switch(db, 0, 99)
        assert result is None


class TestShutdownClosesAllIntervals:
    """Regression: the daemon must close every open interval at shutdown,
    not just the task it tracked at the last switch event. CLI commands
    (cmd_start, cmd_move, cmd_swap) can open intervals on the active
    workspace without notifying the daemon, so a 'close only tracked' fix
    would leak the CLI-opened interval."""

    def test_close_all_intervals_handles_cli_opened_interval(self, db):
        # Daemon "tracks" task A (started by handle_switch on resume)
        a = db.create_task("a")
        db.assign_task(a, 0)
        db.open_interval(a, at="2026-04-06T10:00:00")

        # User ends A and starts B on the same workspace via the CLI; the
        # daemon's tracked_task_id is never updated.
        db.close_interval(a, at="2026-04-06T10:30:00")
        db.end_task(a, at="2026-04-06T10:30:00")
        db.unassign_task(a)
        b = db.create_task("b")
        db.assign_task(b, 0)
        db.open_interval(b, at="2026-04-06T10:30:00")

        # Daemon shutdown: closes ALL open intervals.
        db.close_all_intervals()

        b_intervals = db.get_intervals(b)
        assert len(b_intervals) == 1
        assert b_intervals[0]["end_time"] is not None
