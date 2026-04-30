"""Tests for report generation (text and JSON)."""

import json
import pytest
from db import DB
from report import format_duration, generate_text_report, generate_json_report


@pytest.fixture
def db(tmp_path):
    d = DB(path=tmp_path / "test.db")
    yield d
    d.close()


# ── format_duration ────────────────────────────────────────


class TestFormatDuration:
    def test_seconds_only(self):
        assert format_duration(45) == "0m 45s"

    def test_minutes_and_seconds(self):
        assert format_duration(125) == "2m 05s"

    def test_hours_and_minutes(self):
        assert format_duration(3661) == "1h 01m"

    def test_zero(self):
        assert format_duration(0) == "0m 00s"

    def test_negative_clamps_to_zero(self):
        assert format_duration(-10) == "0m 00s"

    def test_exact_hour(self):
        assert format_duration(3600) == "1h 00m"

    def test_large_value(self):
        assert format_duration(36000) == "10h 00m"


# ── Text report ────────────────────────────────────────────


class TestTextReport:
    def test_no_data(self, db):
        result = generate_text_report(db, since="2026-04-06T00:00:00")
        assert "No data" in result

    def test_contains_task_name(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        report = generate_text_report(db, since="2026-04-06T00:00:00")
        assert "coding" in report

    def test_contains_percentage(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        report = generate_text_report(db, since="2026-04-06T00:00:00")
        assert "100.0%" in report

    def test_contains_timeline(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        report = generate_text_report(db, since="2026-04-06T00:00:00")
        assert "Timeline" in report
        assert "10:00" in report

    def test_midnight_crossing_clamped_in_timeline_and_header(self, db):
        """The text report header bounds, timeline starts and per-row
        durations must match the clamped task totals — otherwise the
        summary contradicts the timeline."""
        tid = db.create_task("late")
        db.open_interval(tid, at="2026-04-05T23:00:00")
        db.close_interval(tid, at="2026-04-06T02:00:00")

        report = generate_text_report(db, since="2026-04-06T00:00:00")
        # Total is 2h
        assert "2h 00m" in report
        # Header should start at 00:00, not 23:00
        assert "00:00 → 02:00" in report
        # Timeline row should also start at 00:00
        assert "00:00 - 02:00" in report
        # 23:00 must not appear anywhere — we're reporting since midnight
        assert "23:00" not in report

    def test_multiple_tasks_show_proportions(self, db):
        t1 = db.create_task("a")
        t2 = db.create_task("b")
        db.open_interval(t1, at="2026-04-06T10:00:00")
        db.close_interval(t1, at="2026-04-06T11:00:00")  # 1h
        db.open_interval(t2, at="2026-04-06T11:00:00")
        db.close_interval(t2, at="2026-04-06T14:00:00")  # 3h

        report = generate_text_report(db, since="2026-04-06T00:00:00")
        assert "25.0%" in report  # task a
        assert "75.0%" in report  # task b


# ── JSON report ────────────────────────────────────────────


class TestJsonReport:
    def test_valid_json(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        result = json.loads(generate_json_report(db, since="2026-04-06T00:00:00"))
        assert "date" in result
        assert "tasks" in result

    def test_task_fields(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        result = json.loads(generate_json_report(db, since="2026-04-06T00:00:00"))
        task = result["tasks"][0]
        assert task["name"] == "coding"
        assert task["total_seconds"] == 3600
        assert task["total_formatted"] == "1h 00m"

    def test_interval_fields(self, db):
        tid = db.create_task("coding")
        db.open_interval(tid, at="2026-04-06T10:00:00")
        db.close_interval(tid, at="2026-04-06T11:00:00")

        result = json.loads(generate_json_report(db, since="2026-04-06T00:00:00"))
        interval = result["tasks"][0]["intervals"][0]
        assert interval["start"] == "2026-04-06T10:00:00"
        assert interval["end"] == "2026-04-06T11:00:00"
        assert interval["seconds"] == 3600

    def test_empty_report(self, db):
        result = json.loads(generate_json_report(db, since="2026-04-06T00:00:00"))
        assert result["tasks"] == []

    def test_midnight_crossing_seconds_clamped(self, db):
        """When `since` is provided, per-interval JSON seconds must reflect
        the same clamped window as task totals. Otherwise the timeline
        contradicts the totals."""
        tid = db.create_task("late")
        db.open_interval(tid, at="2026-04-05T23:00:00")
        db.close_interval(tid, at="2026-04-06T02:00:00")

        result = json.loads(generate_json_report(db, since="2026-04-06T00:00:00"))
        task = result["tasks"][0]
        assert task["total_seconds"] == 7200
        assert task["intervals"][0]["seconds"] == 7200
        # The reported start should be the clamped boundary, not 23:00
        assert task["intervals"][0]["start"] == "2026-04-06T00:00:00"
