"""Startup service check: failed services are asked again until they answer, one message says which are back and how long it took, a still failing one is named once when the time is over, 0 turns it off, and handed-in checks are not repeated."""
import asyncio
import os
import sys

import logging
import types

logging.disable(logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(); sys.modules["config.settings"] = c

os.environ.pop("STARTUP_RECHECK_MINUTES", None)

from core import startup_check as SC

SC.RECHECK_INTERVAL = 0.01
SC.CHECK_TIMEOUT = 0.5

UP = {"GameVault": 0, "qBittorrent": 0, "Jackett": 0}
ASKED = []


async def probe(name):
    ASKED.append(name)
    if UP[name] > 0:
        UP[name] -= 1
        raise RuntimeError("HTTP 503")
    return True


def checks():
    return {name: probe(name) for name in UP}


class Notes:
    def __init__(self): self.sent = []
    async def warning(self, title, description, **k): self.sent.append(("warning", title, description))
    async def success(self, title, description, **k): self.sent.append(("success", title, description))


SC.module_checks = checks


def show(notes):
    for kind, title, description in notes.sent:
        print(f"  [{kind}] {title}: " + " / ".join(line.strip() for line in description.splitlines() if line.strip()))


async def settle(limit=1.0):
    for _ in range(int(limit / 0.01)):
        if not SC._tasks:
            return
        await asyncio.sleep(0.01)


async def main():
    print("== a service that answers later ==")
    notes = Notes(); ASKED.clear()
    UP.update(GameVault=0, qBittorrent=3, Jackett=1)
    failures = await SC.run(notes)
    print("  at startup:", failures)
    await settle()
    show(notes)
    print("  asked again:", [n for n in ASKED[3:]])

    print("== nothing answers before the time is over ==")
    os.environ["STARTUP_RECHECK_MINUTES"] = "1"
    SC.RECHECK_INTERVAL = 0.01
    real = SC.recheck_seconds
    SC.recheck_seconds = lambda: 0.05
    notes = Notes(); ASKED.clear()
    UP.update(GameVault=99, qBittorrent=0, Jackett=0)
    await SC.run(notes)
    await settle()
    show(notes)
    print("  repeated checks stopped:", not SC._tasks)
    SC.recheck_seconds = real

    print("== switched off, and handed-in checks ==")
    os.environ["STARTUP_RECHECK_MINUTES"] = "0"
    notes = Notes(); ASKED.clear()
    UP.update(GameVault=99)
    await SC.run(notes)
    print("  0 minutes: tasks started:", len(SC._tasks), "| messages:", [m[1] for m in notes.sent])
    os.environ["STARTUP_RECHECK_MINUTES"] = "30"
    notes = Notes()
    await SC.run(notes, {"X": probe("GameVault")})
    print("  handed-in checks: tasks started:", len(SC._tasks), "| messages:", [m[1] for m in notes.sent])
    os.environ["STARTUP_RECHECK_MINUTES"] = "x"
    print("  not a number:", SC.recheck_seconds())


asyncio.run(main())
