"""A daily time window such as "02:00-04:00", which may cross midnight."""

import re
from datetime import datetime, timedelta


_PATTERN = re.compile(
    r"^\s*(\d{1,2})(?::(\d{2}))?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*$"
)


def parse(value: str) -> tuple[int, int] | None:
    """(start, end) in minutes after midnight, or None when empty or not a window."""
    match = _PATTERN.match(str(value or ""))

    if not match:
        return None

    sh, sm, eh, em = (int(g) if g else 0 for g in match.groups())

    if sh < 24 and eh < 24 and sm < 60 and em < 60:
        start, end = sh * 60 + sm, eh * 60 + em

        if start != end:
            return start, end

    return None


def inside(span: tuple[int, int], moment: datetime) -> bool:
    """Whether `moment` is in the window (the end minute itself is outside)."""
    minute = moment.hour * 60 + moment.minute
    start, end = span

    if start < end:
        return start <= minute < end

    return minute >= start or minute < end


def next_start(span: tuple[int, int], moment: datetime) -> datetime:
    """When the window next opens (now, when it is open)."""
    if inside(span, moment):
        return moment

    start = moment.replace(hour=span[0] // 60, minute=span[0] % 60, second=0, microsecond=0)

    return start if start > moment else start + timedelta(days=1)


def label(span: tuple[int, int]) -> str:
    """"02:00-04:00" for a window."""
    return "{:02d}:{:02d}-{:02d}:{:02d}".format(span[0] // 60, span[0] % 60, span[1] // 60, span[1] % 60)
