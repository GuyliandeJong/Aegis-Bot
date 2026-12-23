"""
What /alert history shows: the alerts in the activity log, each problem
with its recovery on one line.
"""

import time

from core import activity_log
from utils.formatting import format_compact_duration


MARKS = {"critical": "🔴", "warning": "🟠", "recovered": "🟢", "success": "✅", "info": "🔵"}

PER_PAGE = 5

# Five of these, with their titles, fit in one message.
TEXT_LENGTH = 600


def entries(level: str = "", search: str = "", now: float | None = None) -> list[dict]:
    """
    The alerts of the last 60 days, newest first.

    A recovery is part of the alert it ended ("recovered": its time), so
    it is only listed by itself when that alert is not known or when
    recoveries are asked for.
    """
    now = time.time() if now is None else now
    found = []
    still_open: dict[str, list[dict]] = {}

    for entry in activity_log.since(now - activity_log.KEEP_SECONDS):
        if entry.get("kind") == "alert_dropped":
            still_open.pop(entry.get("problem"), None)

        if entry.get("kind") != "alert":
            continue

        entry = dict(entry)
        ended = [alert for key in entry.get("resolves") or [] for alert in still_open.pop(key, [])]

        for alert in ended:
            alert["recovered"] = entry["time"]

        entry["folded"] = bool(ended)
        found.append(entry)

        if entry.get("problem"):
            still_open.setdefault(entry["problem"], []).append(entry)

    search = search.strip().casefold()

    return [
        entry
        for entry in reversed(found)
        if ((entry.get("level") or "info") == level if level else not entry["folded"])
        and search in f"{entry.get('title')}\n{entry.get('text', '')}".casefold()
    ]


def pages(found: list[dict]) -> int:
    return max(1, -(-len(found) // PER_PAGE))


def describe(found: list[dict], page: int) -> str:
    """One page as text."""
    blocks = []

    for entry in found[page * PER_PAGE:(page + 1) * PER_PAGE]:
        moment = int(entry["time"])
        line = f"{MARKS.get(entry.get('level'), '🔵')} **{str(entry.get('title'))[:120]}**\n<t:{moment}:f>"

        if entry.get("recovered"):
            line += f" · recovered after {format_compact_duration(entry['recovered'] - moment)}"

        text = str(entry.get("text") or "").replace("\n\n", "\n").strip()

        if text:
            text = text if len(text) <= TEXT_LENGTH else text[:TEXT_LENGTH - 1] + "…"
            line += "\n" + "\n".join(f"> {part}" for part in text.splitlines())

        blocks.append(line)

    return "\n\n".join(blocks)[:4096] or "No alerts found."
