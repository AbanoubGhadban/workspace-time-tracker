"""Tests for the daemon listener's on_switch callback logic."""

import pytest
from db import DB


@pytest.fixture
def db(tmp_path):
    d = DB(path=tmp_path / "test.db")
    yield d
    d.close()


def make_on_switch(db):
    """Recreate the on_switch logic from listener.py without needing D-Bus."""

    def on_switch(old_index, new_index):
        old_task = db.get_task_by_workspace(old_index)
        if old_task:
            db.close_interval(old_task["id"])

        new_task = db.get_task_by_workspace(new_index)
        if new_task:
            db.open_interval(new_task["id"])

    return on_switch


class TestOnSwitch:
    def test_closes_old_opens_new(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)
        db.open_interval(t1)

        on_switch = make_on_switch(db)
        on_switch(0, 1)

        # old task's interval should be closed
        intervals_a = db.get_intervals(t1)
        assert intervals_a[0]["end_time"] is not None

        # new task's interval should be open
        intervals_b = db.get_intervals(t2)
        assert len(intervals_b) == 1
        assert intervals_b[0]["end_time"] is None

    def test_switch_to_empty_workspace(self, db):
        t1 = db.create_task("a")
        db.assign_task(t1, 0)
        db.open_interval(t1)

        on_switch = make_on_switch(db)
        on_switch(0, 1)  # WS 1 has no task

        intervals = db.get_intervals(t1)
        assert intervals[0]["end_time"] is not None

    def test_switch_from_empty_workspace(self, db):
        t2 = db.create_task("b")
        db.assign_task(t2, 1)

        on_switch = make_on_switch(db)
        on_switch(0, 1)  # WS 0 has no task

        intervals = db.get_intervals(t2)
        assert len(intervals) == 1
        assert intervals[0]["end_time"] is None

    def test_rapid_switches(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        t3 = db.create_task("c")
        db.assign_task(t1, 0)
        db.assign_task(t2, 1)
        db.assign_task(t3, 2)
        db.open_interval(t1)

        on_switch = make_on_switch(db)
        on_switch(0, 1)
        on_switch(1, 2)
        on_switch(2, 0)

        # t1: 2 intervals (initial closed, reopened)
        assert len(db.get_intervals(t1)) == 2
        # t2: 1 interval (opened then closed)
        i2 = db.get_intervals(t2)
        assert len(i2) == 1
        assert i2[0]["end_time"] is not None
        # t3: 1 interval (opened then closed)
        i3 = db.get_intervals(t3)
        assert len(i3) == 1
        assert i3[0]["end_time"] is not None

    def test_both_workspaces_empty(self, db):
        on_switch = make_on_switch(db)
        # should not raise
        on_switch(0, 1)
