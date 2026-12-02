"""The 'Torrent Stalled' alert waits TORRENT_STALL_HOURS (default 24) at zero speed."""
import asyncio
import logging
import os
import sys
import tempfile
import types
from pathlib import Path

m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings")
c.settings = types.SimpleNamespace(DISCORD_USER_ID="111", QBITTORRENT_HOST="h", QBITTORRENT_PORT=1, QBITTORRENT_TIMEOUT=5,
                                   QBITTORRENT_USERNAME="u", QBITTORRENT_PASSWORD="p", ALERT_CHANNEL_ID=1, MONITOR_INTERVAL=60)
sys.modules["config.settings"] = c

import isolate  # state files go to a temporary folder
import modules.torrents.torrent_health_monitor as THM

Monitor = THM.TorrentHealthMonitor
Monitor.STATE_FILE = Path(tempfile.mkdtemp()) / "th.json"


def seconds(value):
    if value is None:
        os.environ.pop("TORRENT_STALL_HOURS", None)
    else:
        os.environ["TORRENT_STALL_HOURS"] = value
    return Monitor.stall_seconds()


print("== setting ==")
print("  default:", seconds(None) / 3600, "hours")
print("  TORRENT_STALL_HOURS=48:", seconds("48") / 3600, "hours")
print("  TORRENT_STALL_HOURS=0.5:", seconds("0.5") / 3600, "hours")
print("  not a number / 0 / negative keep the default:", [seconds(v) / 3600 for v in ("x", "0", "-3")])
seconds(None)


class Snapshot:
    async def get_torrents_snapshot(self):
        return [{"hash": "aaa", "name": "T", "state": "stalledDL", "dlspeed": 0, "progress": 0.1}]


async def run():
    sent = []

    class Notes:
        def __getattr__(self, level):
            async def send(title, description, **k): sent.append(title)
            return send

    monitor = Monitor(Notes()); monitor.service = Snapshot()
    real = THM.time.time
    start = real()
    print("== alert timing ==")
    for label, hours in (("first scan", 0), ("after 23 h", 23), ("after 25 h", 25), ("after 30 h", 30)):
        THM.time.time = lambda hours=hours: start + hours * 3600
        sent.clear(); await monitor.check()
        print(f"  {label:10} -> {sent or 'no alert'}")
    THM.time.time = real

asyncio.run(run())
