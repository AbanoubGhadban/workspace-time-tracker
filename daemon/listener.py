"""D-Bus listener daemon. Subscribes to workspace switch signals and
opens/closes time intervals for the assigned tasks."""

import asyncio
import signal
from platforms import get_source


async def run_daemon(db):
    source = get_source()

    # Try to resume tracking on the current workspace
    try:
        current_ws = await source.get_active_workspace()
        task = db.get_task_by_workspace(current_ws)
        if task:
            db.open_interval(task["id"])
            print(f"  Tracking: {task['name']} (WS {current_ws + 1})")
    except Exception:
        print("  Extension not running yet. Waiting for signals...")

    def on_switch(old_index, new_index):
        old_task = db.get_task_by_workspace(old_index)
        if old_task:
            db.close_interval(old_task["id"])

        new_task = db.get_task_by_workspace(new_index)
        if new_task:
            db.open_interval(new_task["id"])
            print(f"  Tracking: {new_task['name']} (WS {new_index + 1})")
        else:
            print(f"  WS {new_index + 1}: no task assigned")

    await source.subscribe(on_switch)
    print("  Listening for workspace switches. Ctrl+C to stop.")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def shutdown():
        print("\n  Closing open intervals...")
        db.close_all_intervals()
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, shutdown)

    await stop.wait()
    await source.stop()
