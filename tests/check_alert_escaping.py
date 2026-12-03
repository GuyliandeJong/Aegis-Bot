"""Names with underscores and asterisks reach Discord escaped, so they are not turned into italics."""
import asyncio
import logging
import sys
import types

m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings")
c.settings = types.SimpleNamespace(DISCORD_USER_ID="111", QBITTORRENT_HOST="h", QBITTORRENT_PORT=1, QBITTORRENT_TIMEOUT=5,
                                   QBITTORRENT_USERNAME="u", QBITTORRENT_PASSWORD="p", ALERT_CHANNEL_ID=1, MONITOR_INTERVAL=60)
sys.modules["config.settings"] = c

import isolate  # state files go to a temporary folder
from modules.gamevault.library_monitor import LibraryMonitor
from modules.torrents.torrent_health_monitor import TorrentHealthMonitor
from modules.torrents.torrent_monitor import TorrentMonitor

sent = []


class Notes:
    def __getattr__(self, level):
        async def send(title="", description="", **k): sent.append(description)
        return send


async def main():
    name = "cairn1.1.638(95532)_win_gog"
    game = {"title": "setupcairn-_on_the_trail_deep_water", "version": "1.1.638_x", "size": 6000, "added": 1}
    monitor = LibraryMonitor.__new__(LibraryMonitor); monitor.notification_service = Notes()
    await monitor._announce([game])
    print("  new game alert  :", sent[-1])
    tm = TorrentMonitor.__new__(TorrentMonitor); tm.notification_service = Notes()
    await tm.notify_completed({"hash": "aaa", "name": name, "size": 1, "time_active": 1, "completion_on": 0}, {})
    print("  completed alert :", sent[-1].splitlines()[0])
    hm = TorrentHealthMonitor.__new__(TorrentHealthMonitor); hm.notification_service = Notes()
    await hm.notify_error({"hash": "aaa", "name": name})
    print("  error alert     :", sent[-1])

asyncio.run(main())
