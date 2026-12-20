"""utils.env: on/off, number and text settings read the same way everywhere. Empty or unreadable values give the default, numbers are clamped, text is trimmed."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils import env  # noqa: E402

NAME = "AEGIS_CHECK_SETTING"


def with_value(value, read):
    if value is None:
        os.environ.pop(NAME, None)
    else:
        os.environ[NAME] = value
    try:
        return read()
    finally:
        os.environ.pop(NAME, None)


print("== flag ==")
for value in (None, "", "  ", "true", "TRUE", " yes ", "on", "1", "false", "No", "off", "0", "maybe"):
    on = with_value(value, lambda: env.flag(NAME, True))
    off = with_value(value, lambda: env.flag(NAME, False))
    print(f"{value!r}: default on -> {on} | default off -> {off}")

print("== number ==")
for value in (None, "", "abc", "12", " 7 ", "-5", "500", "3.5"):
    plain = with_value(value, lambda: env.number(NAME, 10))
    clamped = with_value(value, lambda: env.number(NAME, 10, low=0, high=100))
    print(f"{value!r}: plain -> {plain} | 0 to 100 -> {clamped}")

print("== text ==")
for value in (None, "", "  host.example  "):
    print(f"{value!r}: -> {with_value(value, lambda: env.text(NAME))!r} | "
          f"with default -> {with_value(value, lambda: env.text(NAME, 'fallback'))!r}")
