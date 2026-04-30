"""D-Bus listener daemon. Subscribes to workspace switch signals and
opens/closes time intervals for the assigned tasks."""

import asyncio
import errno
import fcntl
import os
import signal
import sys
from datetime import datetime
from pathlib import Path

from platforms import get_source

LOCK_PATH = Path.home() / ".local" / "share" / "workspace-tracker" / "daemon.lock"


def handle_switch(db, old_index, new_index, at=None):
    """Close the interval on `old_index` and open one on `new_index`.

    Extracted as a free function so tests can exercise the real handler
    without spinning up D-Bus. `at` is the ISO timestamp of the switch event;
    None falls back to wall-clock now.
    """
    with db.transaction():
        old_task = db.get_task_by_workspace(old_index)
        if old_task:
            db.close_interval(old_task["id"], at=at)

        new_task = db.get_task_by_workspace(new_index)
        if new_task:
            db.open_interval(new_task["id"], at=at)
            return new_task
        return None


def _acquire_lock():
    """Take an exclusive flock on the daemon lock file. Returns the file
    descriptor (kept open for the daemon's lifetime). Exits if another
    daemon is already running."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(LOCK_PATH), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EACCES):
            print(
                f"Another daemon is already running (lock: {LOCK_PATH}).",
                file=sys.stderr,
            )
            os.close(fd)
            sys.exit(1)
        raise
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    return fd


async def run_daemon(db):
    lock_fd = _acquire_lock()
    source = get_source()
    tracked_task_id = None  # task whose interval THIS daemon opened

    # Try to resume tracking on the current workspace
    try:
        current_ws = await source.get_active_workspace()
        task = db.get_task_by_workspace(current_ws)
        if task:
            with db.transaction():
                db.open_interval(task["id"])
            tracked_task_id = task["id"]
            print(f"  Tracking: {task['name']} (WS {current_ws + 1})")
    except Exception:
        print("  Extension not running yet. Waiting for signals...")

    def on_switch(old_index, new_index, timestamp_ms=None):
        nonlocal tracked_task_id
        at = None
        if timestamp_ms is not None:
            at = datetime.fromtimestamp(
                timestamp_ms / 1000.0
            ).isoformat(timespec="seconds")
        new_task = handle_switch(db, old_index, new_index, at=at)
        tracked_task_id = new_task["id"] if new_task else None
        if new_task:
            print(f"  Tracking: {new_task['name']} (WS {new_index + 1})")
        else:
            print(f"  WS {new_index + 1}: no task assigned")

    await source.subscribe(on_switch)
    print("  Listening for workspace switches. Ctrl+C to stop.")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def shutdown():
        # Close any open intervals. The daemon lock guarantees we are the
        # only daemon, so there is no other writer whose intervals we
        # could clobber. CLI commands (cmd_start, cmd_move, cmd_swap) can
        # open intervals for the active workspace without going through
        # this daemon's tracked_task_id, so closing only that ID would
        # leak any interval the CLI just opened.
        print("\n  Closing open intervals...")
        with db.transaction():
            db.close_all_intervals()
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, shutdown)

    try:
        await stop.wait()
        await source.stop()
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
