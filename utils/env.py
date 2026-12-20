"""
Reading settings from the environment, the same way everywhere.

flag()   for on/off settings: 1, true, yes, on / 0, false, no, off; anything
         else, an empty value included, gives the default.
number() for whole numbers: a value that is not a number gives the default,
         and the result is kept between low and high when they are given.
text()   for text: the value with spaces around it removed.
"""

import os

TRUE = frozenset({"1", "true", "yes", "on"})
FALSE = frozenset({"0", "false", "no", "off"})


def text(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def flag(name: str, default: bool) -> bool:
    value = os.getenv(name, "").strip().lower()

    if value in TRUE:
        return True

    if value in FALSE:
        return False

    return default


def number(name: str, default: int, low: int | None = None, high: int | None = None) -> int:
    try:
        value = int(os.getenv(name, "").strip())
    except ValueError:
        return default

    if low is not None:
        value = max(low, value)

    if high is not None:
        value = min(high, value)

    return value
