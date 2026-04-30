#!/usr/bin/env python3
"""wt — workspace time tracker CLI.

Usage:
    wt daemon                      Start workspace switch listener
    wt start "task" [--ws N] [--at HH:MM | --ago 1h30m]  Start a task
    wt end ["task" | --ws N] [--at HH:MM | --ago 1h30m]  End a task
    wt move ["task"] --to N        Move a task to another workspace
    wt swap N M                    Swap tasks between two workspaces
    wt rename "name" [--ws N]      Rename current workspace's task
    wt status                      Show active tasks and elapsed time
    wt report [--save] [--json]    Generate session report
"""

import argparse
import asyncio
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from db import DB, AmbiguousTaskName
from report import format_duration, generate_text_report, generate_json_report


def _ws_index(value):
    """argparse type for a 0-based workspace index. Rejects negatives."""
    try:
        i = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not an integer")
    if i < 0:
        raise argparse.ArgumentTypeError(
            f"workspace index must be >= 0 (got {i})"
        )
    return i

REPORTS_DIR = Path.home() / ".local" / "share" / "workspace-tracker" / "reports"


# ── Helpers ────────────────────────────────────────────────

def _get_current_workspace():
    """Query the platform extension for the active workspace. Returns None on failure."""
    try:
        from platforms import get_source
        source = get_source()

        async def _query():
            ws = await source.get_active_workspace()
            await source.stop()
            return ws

        return asyncio.run(_query())
    except Exception:
        return None


def _parse_ago(value):
    """Parse a duration string like '1h', '30m', '1h30m', '90s' into a timedelta."""
    pattern = r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$'
    m = re.fullmatch(pattern, value)
    if not m or not any(m.groups()):
        print(f"Invalid duration: '{value}'. Use e.g. 1h, 30m, 1h30m, 90s", file=sys.stderr)
        sys.exit(1)
    h, mins, s = (int(g) if g else 0 for g in m.groups())
    return timedelta(hours=h, minutes=mins, seconds=s)


def _resolve_time(args):
    """Return an ISO timestamp from --at or --ago flags, or None for 'now'."""
    at = getattr(args, "at", None)
    ago = getattr(args, "ago", None)
    if at and ago:
        print("Cannot use both --at and --ago.", file=sys.stderr)
        sys.exit(1)
    if at:
        try:
            t = datetime.strptime(at, "%H:%M").replace(
                year=datetime.now().year,
                month=datetime.now().month,
                day=datetime.now().day,
            )
            if t > datetime.now():
                print("--at time is in the future.", file=sys.stderr)
                sys.exit(1)
            return t.isoformat(timespec="seconds")
        except ValueError:
            print(f"Invalid time: '{at}'. Use HH:MM format.", file=sys.stderr)
            sys.exit(1)
    if ago:
        delta = _parse_ago(ago)
        t = datetime.now() - delta
        return t.isoformat(timespec="seconds")
    return None


def _resolve_workspace(args):
    """Return workspace index from --ws flag or auto-detection."""
    ws = getattr(args, "ws", None)
    if ws is not None:
        return ws
    ws = _get_current_workspace()
    if ws is None:
        print(
            "Cannot detect workspace. Is the extension running?\n"
            "Use --ws to specify manually.",
            file=sys.stderr,
        )
        sys.exit(1)
    return ws


# ── Commands ───────────────────────────────────────────────

def cmd_daemon(args, db):
    from listener import run_daemon
    print("Workspace tracker daemon")
    asyncio.run(run_daemon(db))


def cmd_start(args, db):
    ws = _resolve_workspace(args)
    start_time = _resolve_time(args)
    # Capture current workspace BEFORE taking the write lock so we don't
    # hold the DB while doing a D-Bus round-trip.
    current_ws = _get_current_workspace()
    with db.transaction():
        existing = db.get_task_by_workspace(ws)
        if existing:
            print(
                f"WS {ws + 1} already has '{existing['name']}'. End it first.",
                file=sys.stderr,
            )
            sys.exit(1)
        task_id = db.create_task(args.name, at=start_time)
        db.assign_task(task_id, ws)
        if current_ws == ws:
            db.open_interval(task_id, at=start_time)
    suffix = f" (as of {start_time[11:16]})" if start_time else ""
    print(f"Started '{args.name}' on WS {ws + 1}{suffix}")


def cmd_end(args, db):
    end_time = _resolve_time(args)
    with db.transaction():
        if args.name:
            try:
                task = db.get_task_by_name(args.name)
            except AmbiguousTaskName as e:
                print(str(e), file=sys.stderr)
                sys.exit(1)
            if not task:
                print(f"No active task named '{args.name}'", file=sys.stderr)
                sys.exit(1)
        else:
            ws = _resolve_workspace(args)
            task = db.get_task_by_workspace(ws)
            if not task:
                print(f"No task on WS {ws + 1}", file=sys.stderr)
                sys.exit(1)

        db.close_interval(task["id"], at=end_time)
        total = db.get_task_total_seconds(task["id"])
        db.end_task(task["id"], at=end_time)
        db.unassign_task(task["id"])
    suffix = f" (as of {end_time[11:16]})" if end_time else ""
    print(f"Ended '{task['name']}' \u2014 total: {format_duration(total)}{suffix}")


def cmd_move(args, db):
    to_ws = args.to
    current_ws = _get_current_workspace()
    with db.transaction():
        if args.name:
            try:
                task = db.get_task_by_name(args.name)
            except AmbiguousTaskName as e:
                print(str(e), file=sys.stderr)
                sys.exit(1)
        else:
            ws = _resolve_workspace(args)
            task = db.get_task_by_workspace(ws)

        if not task:
            print("Task not found.", file=sys.stderr)
            sys.exit(1)

        existing = db.get_task_by_workspace(to_ws)
        if existing:
            print(
                f"WS {to_ws + 1} already has '{existing['name']}'.",
                file=sys.stderr,
            )
            sys.exit(1)

        db.close_interval(task["id"])
        db.move_task(task["id"], to_ws)
        if current_ws == to_ws:
            db.open_interval(task["id"])

    print(f"Moved '{task['name']}' \u2192 WS {to_ws + 1}")


def cmd_swap(args, db):
    current_ws = _get_current_workspace()
    with db.transaction():
        t1 = db.get_task_by_workspace(args.ws1)
        t2 = db.get_task_by_workspace(args.ws2)

        if not t1 and not t2:
            print("Both workspaces are empty.", file=sys.stderr)
            sys.exit(1)

        if t1:
            db.close_interval(t1["id"])
        if t2:
            db.close_interval(t2["id"])

        db.swap_tasks(args.ws1, args.ws2)

        # Resume tracking on whichever task is now under the cursor
        if current_ws == args.ws1 and t2:
            db.open_interval(t2["id"])
        elif current_ws == args.ws2 and t1:
            db.open_interval(t1["id"])

    n1 = t1["name"] if t1 else "(empty)"
    n2 = t2["name"] if t2 else "(empty)"
    print(f"Swapped: '{n1}' (\u2192 WS {args.ws2 + 1}) \u2194 '{n2}' (\u2192 WS {args.ws1 + 1})")


def cmd_rename(args, db):
    with db.transaction():
        ws = _resolve_workspace(args)
        task = db.get_task_by_workspace(ws)
        if not task:
            print(f"No task on WS {ws + 1}", file=sys.stderr)
            sys.exit(1)
        db.rename_task(task["id"], args.name)
    print(f"Renamed \u2192 '{args.name}'")


def cmd_status(args, db):
    tasks = db.get_active_tasks()
    if not tasks:
        print("  No active tasks.")
        return

    current_ws = _get_current_workspace()

    print(f"\n  {'ACTIVE TASKS':<30} {'ELAPSED':>10}")
    print(f"  {'\u2500' * 42}")
    for t in tasks:
        marker = " \u25cf" if t["workspace_index"] == current_ws else "  "
        dur = format_duration(t["total_seconds"])
        print(
            f"  WS {t['workspace_index'] + 1}  {t['name']:<24}{marker} {dur:>8}"
        )
    print()


def cmd_report(args, db):
    since = datetime.combine(date.today(), datetime.min.time()).isoformat()

    if args.json:
        output = generate_json_report(db, since)
    else:
        output = generate_text_report(db, since)

    print(output)

    if args.save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        ext = ".json" if args.json else ".txt"
        path = REPORTS_DIR / f"{date.today().isoformat()}{ext}"
        path.write_text(output)
        print(f"  Saved to {path}")


# ── CLI ────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(prog="wt", description="Workspace time tracker")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("daemon", help="Start workspace switch listener")

    p = sub.add_parser("start", help="Start a task")
    p.add_argument("name", help="Task name")
    p.add_argument("--ws", type=_ws_index, help="Workspace index (0-based)")
    p.add_argument("--at", help="Start time as HH:MM (e.g. 09:00)")
    p.add_argument("--ago", help="How long ago it started (e.g. 1h, 30m, 1h30m)")

    p = sub.add_parser("end", help="End a task")
    p.add_argument("name", nargs="?", help="Task name (or uses current workspace)")
    p.add_argument("--ws", type=_ws_index, help="Workspace index")
    p.add_argument("--at", help="End time as HH:MM (e.g. 14:30)")
    p.add_argument("--ago", help="How long ago it ended (e.g. 1h, 30m, 1h30m)")

    p = sub.add_parser("move", help="Move task to another workspace")
    p.add_argument("name", nargs="?", help="Task name (or uses current workspace)")
    p.add_argument("--to", type=_ws_index, required=True,
                   help="Target workspace (0-based)")

    p = sub.add_parser("swap", help="Swap tasks between two workspaces")
    p.add_argument("ws1", type=_ws_index, help="First workspace (0-based)")
    p.add_argument("ws2", type=_ws_index, help="Second workspace (0-based)")

    p = sub.add_parser("rename", help="Rename current workspace's task")
    p.add_argument("name", help="New task name")
    p.add_argument("--ws", type=_ws_index, help="Workspace index")

    sub.add_parser("status", help="Show active tasks")

    p = sub.add_parser("report", help="Generate session report")
    p.add_argument("--save", action="store_true", help="Save report to file")
    p.add_argument("--json", action="store_true", help="Output as JSON")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    db = DB()
    try:
        COMMANDS[args.command](args, db)
    finally:
        db.close()


COMMANDS = {
    "daemon": cmd_daemon,
    "start": cmd_start,
    "end": cmd_end,
    "move": cmd_move,
    "swap": cmd_swap,
    "rename": cmd_rename,
    "status": cmd_status,
    "report": cmd_report,
}

if __name__ == "__main__":
    main()
