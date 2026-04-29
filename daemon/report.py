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

    starts = [i["start_time"] for i in intervals]
    ends = [i["end_time"] or datetime.now().isoformat() for i in intervals]
    t0 = min(starts)[11:16] if starts else "?"
    t1 = max(ends)[11:16] if ends else "?"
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
        s = datetime.fromisoformat(i["start_time"])
        e = datetime.fromisoformat(i["end_time"]) if i["end_time"] else datetime.now()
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

    for t in tasks:
        intervals = db.get_intervals(t["id"])
        result["tasks"].append({
            "name": t["name"],
            "total_seconds": t["total_seconds"],
            "total_formatted": format_duration(t["total_seconds"]),
            "intervals": [
                {
                    "start": i["start_time"],
                    "end": i["end_time"],
                    "seconds": int(
                        (
                            datetime.fromisoformat(
                                i["end_time"] or datetime.now().isoformat()
                            )
                            - datetime.fromisoformat(i["start_time"])
                        ).total_seconds()
                    ),
                }
                for i in intervals
            ],
        })

    return json.dumps(result, indent=2)
