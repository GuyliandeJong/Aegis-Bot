"""
What /alert history shows: the alerts in the activity log as rows, one per
problem and day.

A row holds every alert ("step") it stands for: the warning and the
critical alert of one problem, or the same alert ten times in a day.
"""

import re
import time
from datetime import datetime

from core import activity_log
from utils.formatting import format_compact_duration


MARKS = {"critical": "🔴", "warning": "🟠", "recovered": "🟢", "success": "🟢", "info": "🔵"}
SEVERITY = {"critical": 2, "warning": 1}

# What can be shown, in the order of the menu.
FILTERS = {
    "problems": "Problems",
    "open": "Still open",
    "critical": "Critical only",
    "warning": "Warnings only",
    "other": "Downloads, recoveries and info",
    "all": "Everything",
}

PER_PAGE = 12
DETAIL_LENGTH = 3900


def _day(moment: float) -> str:
    return datetime.fromtimestamp(moment).strftime("%Y-%m-%d")


def clean(title) -> str:
    """A title without the emoji some start with: a row has its own mark."""
    return re.sub(r"^[^\w\s\[(<\"'`*]+\s*", "", str(title or "")) or "Alert"


def rows(show: str = "problems", search: str = "", now: float | None = None) -> list[dict]:
    """The rows of the last 60 days, the newest first."""
    now = time.time() if now is None else now
    found: list[dict] = []
    still_open: dict[str, dict] = {}

    for entry in activity_log.since(now - activity_log.KEEP_SECONDS):
        problem = entry.get("problem")

        if entry.get("kind") == "alert_dropped" and problem in still_open:
            still_open.pop(problem)["open"] = False

        if entry.get("kind") != "alert":
            continue

        ended = [still_open.pop(key) for key in entry.get("resolves") or [] if key in still_open]

        for row in ended:
            row["open"] = False
            row["seconds"] = entry["time"] - row["start"]
            row["steps"].append(entry)

        # A recovery is part of the row it ended.
        if ended:
            continue

        level = entry.get("level") or "info"

        if problem in still_open:
            row = still_open[problem]
            row["steps"].append(entry)

            if SEVERITY.get(level, 0) >= SEVERITY.get(row["level"], 0):
                row.update(level=level, title=clean(entry.get("title")))

            continue

        row = {
            "start": entry["time"], "level": level, "title": clean(entry.get("title")),
            "steps": [entry], "open": bool(problem), "seconds": None, "times": 1,
        }
        found.append(row)

        if problem:
            still_open[problem] = row

    merged: dict[tuple, dict] = {}

    for row in reversed(found):
        key = (_day(row["start"]), row["level"], row["title"])
        first = merged.setdefault(key, row)

        if first is not row:
            first["times"] += 1
            first["steps"] = row["steps"] + first["steps"]
            first["open"] = first["open"] or row["open"]

    search = search.strip().casefold()

    return [row for row in merged.values() if _shown(row, show) and _matches(row, search)]


def _shown(row: dict, show: str) -> bool:
    if show == "all":
        return True

    if show == "open":
        return row["open"]

    if show in SEVERITY:
        return row["level"] == show

    return (row["level"] in SEVERITY) == (show == "problems")


def _matches(row: dict, search: str) -> bool:
    return not search or any(
        search in f"{step.get('title')}\n{step.get('text', '')}".casefold() for step in row["steps"]
    )


def pages(found: list[dict]) -> int:
    return max(1, -(-len(found) // PER_PAGE))


def on_page(found: list[dict], page: int) -> list[dict]:
    return found[page * PER_PAGE:(page + 1) * PER_PAGE]


def status(row: dict) -> str:
    """How it ended; nothing when the alert has no recovery or it is not known."""
    if row["open"]:
        return "still open"

    if row["seconds"] is not None:
        return f"recovered after {format_compact_duration(row['seconds'])}"

    return ""


def describe(found: list[dict], page: int) -> str:
    """One page: a line per row under the day it happened."""
    lines = []
    day = None

    for row in on_page(found, page):
        moment = int(row["start"])

        if _day(moment) != day:
            day = _day(moment)
            lines.append(("\n" if lines else "") + f"**<t:{moment}:D>**")

        line = f"{MARKS.get(row['level'], '🔵')} <t:{moment}:t> {row['title'][:100]}"

        if row["times"] > 1:
            line += f" **×{row['times']}**"

        if status(row):
            line += f" · {'**still open**' if row['open'] else status(row)}"

        lines.append(line)

    return "\n".join(lines) or "Nothing here in the last 60 days."


def detail(row: dict) -> str:
    """Everything one row stands for, the newest first."""
    blocks = []
    length = 0

    for index, step in enumerate(reversed(row["steps"])):
        text = str(step.get("text") or "No text was kept for this alert.").strip()
        block = f"{MARKS.get(step.get('level'), '🔵')} **{clean(step.get('title'))[:150]}** · <t:{int(step['time'])}:f>\n{text}"

        if length + len(block) > DETAIL_LENGTH:
            blocks.append(f"…and {len(row['steps']) - index} earlier.")
            break

        blocks.append(block)
        length += len(block) + 2

    return "\n\n".join(blocks)
