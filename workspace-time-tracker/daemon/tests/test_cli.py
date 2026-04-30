"""Tests for CLI helpers (_parse_ago, _resolve_time) and command functions."""

import argparse
import pytest
from unittest.mock import patch
from datetime import datetime, timedelta

from db import DB, AmbiguousTaskName

# We need to import from wt but it imports `from platforms import get_source`
# at the top-level of some functions. Patch _get_current_workspace for commands
# that use it.
import wt


@pytest.fixture
def db(tmp_path):
    d = DB(path=tmp_path / "test.db")
    yield d
    d.close()


# ── _parse_ago ─────────────────────────────────────────────


class TestParseAgo:
    def test_hours(self):
        assert wt._parse_ago("2h") == timedelta(hours=2)

    def test_minutes(self):
        assert wt._parse_ago("30m") == timedelta(minutes=30)

    def test_seconds(self):
        assert wt._parse_ago("90s") == timedelta(seconds=90)

    def test_combined_hm(self):
        assert wt._parse_ago("1h30m") == timedelta(hours=1, minutes=30)

    def test_combined_hms(self):
        assert wt._parse_ago("1h30m15s") == timedelta(hours=1, minutes=30, seconds=15)

    def test_invalid_exits(self):
        with pytest.raises(SystemExit):
            wt._parse_ago("abc")

    def test_empty_exits(self):
        with pytest.raises(SystemExit):
            wt._parse_ago("")


# ── _resolve_time ──────────────────────────────────────────


class TestResolveTime:
    def test_returns_none_when_no_flags(self):
        args = argparse.Namespace(at=None, ago=None)
        assert wt._resolve_time(args) is None

    def test_at_flag(self):
        now = datetime.now()
        # Use a time that's definitely in the past today
        past_time = (now - timedelta(hours=2)).strftime("%H:%M")
        args = argparse.Namespace(at=past_time, ago=None)
        result = wt._resolve_time(args)
        assert past_time in result

    def test_ago_flag(self):
        args = argparse.Namespace(at=None, ago="1h")
        before = datetime.now() - timedelta(hours=1, seconds=5)
        result = wt._resolve_time(args)
        after = datetime.now() - timedelta(hours=1)
        result_dt = datetime.fromisoformat(result)
        assert before <= result_dt <= after + timedelta(seconds=5)

    def test_both_flags_exits(self):
        args = argparse.Namespace(at="10:00", ago="1h")
        with pytest.raises(SystemExit):
            wt._resolve_time(args)

    def test_future_time_exits(self):
        future = (datetime.now() + timedelta(hours=2)).strftime("%H:%M")
        args = argparse.Namespace(at=future, ago=None)
        with pytest.raises(SystemExit):
            wt._resolve_time(args)

    def test_invalid_at_format_exits(self):
        args = argparse.Namespace(at="not-a-time", ago=None)
        with pytest.raises(SystemExit):
            wt._resolve_time(args)


# ── cmd_start ──────────────────────────────────────────────


class TestCmdStart:
    def test_creates_task_and_interval_on_current_ws(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=0):
            args = argparse.Namespace(name="coding", ws=0, at=None, ago=None)
            wt.cmd_start(args, db)

        task = db.get_task_by_workspace(0)
        assert task["name"] == "coding"
        intervals = db.get_intervals(task["id"])
        assert len(intervals) == 1
        assert intervals[0]["end_time"] is None

    def test_no_interval_when_starting_on_different_ws(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=1):
            args = argparse.Namespace(name="coding", ws=0, at=None, ago=None)
            wt.cmd_start(args, db)

        task = db.get_task_by_workspace(0)
        assert task["name"] == "coding"
        intervals = db.get_intervals(task["id"])
        assert len(intervals) == 0

    def test_with_at_flag(self, db):
        past = (datetime.now() - timedelta(hours=1)).strftime("%H:%M")
        with patch.object(wt, '_get_current_workspace', return_value=0):
            args = argparse.Namespace(name="coding", ws=0, at=past, ago=None)
            wt.cmd_start(args, db)

        task = db.get_task_by_workspace(0)
        intervals = db.get_intervals(task["id"])
        assert past in intervals[0]["start_time"]

    def test_rejects_duplicate_workspace(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=0):
            args = argparse.Namespace(name="a", ws=0, at=None, ago=None)
            wt.cmd_start(args, db)

        args2 = argparse.Namespace(name="b", ws=0, at=None, ago=None)
        with pytest.raises(SystemExit):
            wt.cmd_start(args2, db)


# ── cmd_end ────────────────────────────────────────────────


class TestCmdEnd:
    def _start_task(self, db, name="coding", ws=0):
        with patch.object(wt, '_get_current_workspace', return_value=ws):
            args = argparse.Namespace(name=name, ws=ws, at=None, ago=None)
            wt.cmd_start(args, db)

    def test_ends_task_by_name(self, db):
        self._start_task(db, "coding", ws=0)
        args = argparse.Namespace(name="coding", ws=None, at=None, ago=None)
        wt.cmd_end(args, db)

        assert db.get_task_by_name("coding") is None

    def test_ends_task_by_workspace(self, db):
        self._start_task(db, "coding", ws=1)
        args = argparse.Namespace(name=None, ws=1, at=None, ago=None)
        wt.cmd_end(args, db)

        assert db.get_task_by_workspace(1) is None

    def test_end_with_at_backdates(self, db):
        self._start_task(db, "coding", ws=0)
        task = db.get_task_by_workspace(0)

        past = (datetime.now() - timedelta(hours=1)).strftime("%H:%M")
        args = argparse.Namespace(name="coding", ws=None, at=past, ago=None)
        wt.cmd_end(args, db)

        intervals = db.get_intervals(task["id"])
        assert past in intervals[0]["end_time"]

    def test_end_nonexistent_name_exits(self, db):
        args = argparse.Namespace(name="nope", ws=None, at=None, ago=None)
        with pytest.raises(SystemExit):
            wt.cmd_end(args, db)

    def test_end_empty_workspace_exits(self, db):
        args = argparse.Namespace(name=None, ws=5, at=None, ago=None)
        with pytest.raises(SystemExit):
            wt.cmd_end(args, db)

    def test_end_ambiguous_name_exits(self, db, capsys):
        # Two active tasks with the same name
        with patch.object(wt, '_get_current_workspace', return_value=0):
            wt.cmd_start(
                argparse.Namespace(name="dup", ws=0, at=None, ago=None), db
            )
        with patch.object(wt, '_get_current_workspace', return_value=1):
            wt.cmd_start(
                argparse.Namespace(name="dup", ws=1, at=None, ago=None), db
            )

        args = argparse.Namespace(name="dup", ws=None, at=None, ago=None)
        with pytest.raises(SystemExit):
            wt.cmd_end(args, db)
        # User-facing error mentions disambiguation
        assert "disambiguate" in capsys.readouterr().err.lower()


class TestArgparseValidation:
    def test_negative_ws_rejected_on_start(self):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="command")
        p = sub.add_parser("start")
        p.add_argument("name")
        p.add_argument("--ws", type=wt._ws_index)

        with pytest.raises(SystemExit):
            parser.parse_args(["start", "foo", "--ws", "-1"])

    def test_zero_ws_accepted(self):
        assert wt._ws_index("0") == 0

    def test_positive_ws_accepted(self):
        assert wt._ws_index("3") == 3

    def test_non_int_rejected(self):
        with pytest.raises(argparse.ArgumentTypeError):
            wt._ws_index("abc")


# ── cmd_rename ─────────────────────────────────────────────


class TestCmdRename:
    def test_renames_task(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=0):
            start = argparse.Namespace(name="old", ws=0, at=None, ago=None)
            wt.cmd_start(start, db)

        rename = argparse.Namespace(name="new", ws=0)
        wt.cmd_rename(rename, db)

        assert db.get_task_by_workspace(0)["name"] == "new"

    def test_rename_empty_workspace_exits(self, db):
        args = argparse.Namespace(name="new", ws=5)
        with pytest.raises(SystemExit):
            wt.cmd_rename(args, db)


# ── cmd_move ───────────────────────────────────────────────


class TestCmdMove:
    def test_moves_task(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=0):
            start = argparse.Namespace(name="coding", ws=0, at=None, ago=None)
            wt.cmd_start(start, db)

        with patch.object(wt, '_get_current_workspace', return_value=None):
            move = argparse.Namespace(name="coding", to=2, ws=None)
            wt.cmd_move(move, db)

        assert db.get_task_by_workspace(0) is None
        assert db.get_task_by_workspace(2)["name"] == "coding"

    def test_move_to_occupied_exits(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=0):
            s1 = argparse.Namespace(name="a", ws=0, at=None, ago=None)
            wt.cmd_start(s1, db)
        with patch.object(wt, '_get_current_workspace', return_value=1):
            s2 = argparse.Namespace(name="b", ws=1, at=None, ago=None)
            wt.cmd_start(s2, db)

        move = argparse.Namespace(name="a", to=1, ws=None)
        with pytest.raises(SystemExit):
            wt.cmd_move(move, db)


# ── cmd_swap ───────────────────────────────────────────────


class TestCmdSwap:
    def test_swaps_two_tasks(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=0):
            s1 = argparse.Namespace(name="a", ws=0, at=None, ago=None)
            wt.cmd_start(s1, db)
        with patch.object(wt, '_get_current_workspace', return_value=1):
            s2 = argparse.Namespace(name="b", ws=1, at=None, ago=None)
            wt.cmd_start(s2, db)

        with patch.object(wt, '_get_current_workspace', return_value=None):
            swap = argparse.Namespace(ws1=0, ws2=1)
            wt.cmd_swap(swap, db)

        assert db.get_task_by_workspace(0)["name"] == "b"
        assert db.get_task_by_workspace(1)["name"] == "a"

    def test_swap_both_empty_exits(self, db):
        with patch.object(wt, '_get_current_workspace', return_value=None):
            swap = argparse.Namespace(ws1=0, ws2=1)
            with pytest.raises(SystemExit):
                wt.cmd_swap(swap, db)
