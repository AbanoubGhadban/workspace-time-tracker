"""Report generation in text and JSON formats."""

import json
from datetime import datetime, date


def format_duration(seconds):
    seconds = max(0, int(seconds))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}h {m:02d}m"
    return f"{m}m {s:02d}s"


def _bar(fraction, width=20):
    filled = int(fraction * width)
    return "\u2588" * filled + "\u2591" * (width - filled)


def generate_text_report(db, since=None):
    tasks = db.get_tasks_with_time(since)
    intervals = db.get_all_intervals(since)

    if not tasks:
        return "  No data to report."

    total = sum(t["total_seconds"] for t in tasks)
    if total == 0:
        return "  No tracked time."

    since_dt = datetime.fromisoformat(since) if since else None

    def _effective_start(iso):
        s = datetime.fromisoformat(iso)
        return max(s, since_dt) if since_dt else s

    def _effective_end(iso):
        return datetime.fromisoformat(iso) if iso else datetime.now()

    # Header bounds reflect the clamped reporting window so they match
    # the totals (which are also clamped to `since`).
    start_dts = [_effective_start(i["start_time"]) for i in intervals]
    end_dts = [_effective_end(i["end_time"]) for i in intervals]
    t0 = min(start_dts).strftime("%H:%M") if start_dts else "?"
    t1 = max(end_dts).strftime("%H:%M") if end_dts else "?"
    today = date.today().isoformat()
    max_name = max(len(t["name"]) for t in tasks)

    lines = [
        "",
        "\u2550" * 52,
        f"  Session Report \u2014 {today}",
        f"  {t0} \u2192 {t1} ({format_duration(total)})",
        "\u2550" * 52,
        "",
    ]

    for t in tasks:
        pct = t["total_seconds"] / total * 100
        bar = _bar(t["total_seconds"] / total)
        dur = format_duration(t["total_seconds"])
        lines.append(
            f"  {t['name']:<{max_name}}  {dur:>8}  {bar}  {pct:4.1f}%"
        )

    lines.append("")
    lines.append("\u2500" * 52)
    lines.append("  Timeline:")
    lines.append("\u2500" * 52)

    for i in intervals:
        s = _effective_start(i["start_time"])
        e = _effective_end(i["end_time"])
        dur = format_duration((e - s).total_seconds())
        lines.append(
            f"  {s.strftime('%H:%M')} - {e.strftime('%H:%M')}"
            f"   {i['task_name']:<{max_name}}  ({dur})"
        )

    lines.append("\u2550" * 52)
    lines.append("")
    return "\n".join(lines)


def generate_json_report(db, since=None):
    tasks = db.get_tasks_with_time(since)
    result = {"date": date.today().isoformat(), "tasks": []}
    since_dt = datetime.fromisoformat(since) if since else None

    for t in tasks:
        intervals = db.get_intervals(t["id"], since=since)
        items = []
        for i in intervals:
            start_dt = datetime.fromisoformat(i["start_time"])
            end_dt = (datetime.fromisoformat(i["end_time"])
                      if i["end_time"] else datetime.now())
            # Clamp to the report window so per-interval seconds are
            # consistent with the task's clamped total.
            effective_start = (max(start_dt, since_dt)
                               if since_dt else start_dt)
            items.append({
                "start": effective_start.isoformat(timespec="seconds"),
                "end": i["end_time"],
                "seconds": int((end_dt - effective_start).total_seconds()),
            })
        result["tasks"].append({
            "name": t["name"],
            "total_seconds": t["total_seconds"],
            "total_formatted": format_duration(t["total_seconds"]),
            "intervals": items,
        })

    return json.dumps(result, indent=2)
