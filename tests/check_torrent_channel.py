"""Download messages in a channel of their own: TORRENT_CHANNEL_ID sends the torrent monitors' and the music jobs' messages there; without it, or when the channel does not exist, they use the alert channel; VPN, peers and other alerts stay in the alert channel."""
import asyncio
import logging
import os
import sys
import types

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings")
c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, GUILD_ID=1, DISCORD_USER_ID="", QBITTORRENT_HOST="h", QBITTORRENT_PORT=1,
                                   QBITTORRENT_TIMEOUT=5, QBITTORRENT_USERNAME="u", QBITTORRENT_PASSWORD="p")
sys.modules["config.settings"] = c
os.environ.pop("TORRENT_CHANNEL_ID", None)

import discord
from core.notification_service import NotificationService
import isolate  # state files go to a temporary folder


class Channel:
    def __init__(self, id, name): self.id = id; self.name = name; self.sent = []
    async def send(self, **k): self.sent.append(k["embed"].title); return types.SimpleNamespace()


ALERTS, TORRENTS, OTHER = Channel(10, "aegis-alerts"), Channel(20, "Aegis-Torrents"), Channel(30, "general")
BOT = types.SimpleNamespace(get_channel=lambda cid: {10: ALERTS, 20: TORRENTS, 30: OTHER}.get(cid),
                            get_all_channels=lambda: [ALERTS, TORRENTS, OTHER])


async def post(service, title):
    await service.info(title, "text")


async def main():
    base = NotificationService(BOT)
    print("== without the setting ==")
    print("  routed is the same service:", base.routed("torrents") is base)
    await post(base.routed("torrents"), "a"); print("  posted in the alert channel:", ALERTS.sent, "| torrents channel:", TORRENTS.sent)

    print("== by id ==")
    os.environ["TORRENT_CHANNEL_ID"] = "20"
    TORRENTS.sent.clear(); await post(base.routed("torrents"), "b")
    print("  20 ->", TORRENTS.sent, "| the alert channel got nothing new:", ALERTS.sent == ["a"])
    print("== a name is not an id ==")
    os.environ["TORRENT_CHANNEL_ID"] = "aegis-torrents"; TORRENTS.sent.clear(); ALERTS.sent.clear()
    await post(base.routed("torrents"), "c")
    print("  falls back to the alert channel:", ALERTS.sent, "| torrents channel:", TORRENTS.sent)
    os.environ["TORRENT_CHANNEL_ID"] = "20"

    print("== other alerts keep the alert channel ==")
    ALERTS.sent.clear(); TORRENTS.sent.clear(); await post(base, "d")
    print("  unrouted service:", ALERTS.sent, "| torrents channel:", TORRENTS.sent)
    print("  an unknown area:", base.routed("nothing") is base)

    print("== a channel that does not exist ==")
    os.environ["TORRENT_CHANNEL_ID"] = "999"; ALERTS.sent.clear()
    service = base.routed("torrents"); await post(service, "e"); await post(service, "f")
    print("  falls back to the alert channel:", ALERTS.sent, "| warned once:", service._missing_logged)
    del os.environ["TORRENT_CHANNEL_ID"]

    print("== which monitors post there ==")
    from modules.torrents.torrent_monitor import TorrentMonitor
    from modules.torrents.torrent_health_monitor import TorrentHealthMonitor
    from modules.torrents.seed_cleanup_monitor import SeedCleanupMonitor
    from modules.torrents.dead_torrent_monitor import DeadTorrentMonitor
    from modules.torrents.vpn_monitor import VpnMonitor
    from modules.torrents.peers_monitor import NoPeersMonitor
    from modules.music.discovery_monitor import DiscoveryMonitor
    from modules.music.playlist_monitor import PlaylistMonitor
    area = lambda cls: getattr(cls, "channel_area", None)
    print("  downloads:", [cls.__name__ for cls in (TorrentMonitor, TorrentHealthMonitor, SeedCleanupMonitor, DeadTorrentMonitor, DiscoveryMonitor, PlaylistMonitor) if area(cls) == "torrents"])
    print("  alert channel:", [cls.__name__ for cls in (VpnMonitor, NoPeersMonitor) if area(cls) is None])


asyncio.run(main())
