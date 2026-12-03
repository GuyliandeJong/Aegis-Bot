"""The weekly summary is posted in a dated thread under a short note in the alert channel."""
import asyncio
import logging
import sys
import types
from datetime import datetime

m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings")
c.settings = types.SimpleNamespace(DISCORD_USER_ID="111", QBITTORRENT_HOST="h", QBITTORRENT_PORT=1, QBITTORRENT_TIMEOUT=5,
                                   QBITTORRENT_USERNAME="u", QBITTORRENT_PASSWORD="p", ALERT_CHANNEL_ID=1, MONITOR_INTERVAL=60)
sys.modules["config.settings"] = c

import discord
import isolate  # state files go to a temporary folder
from core.notification_service import NotificationService
from modules.general.weekly_summary_monitor import WeeklySummaryMonitor


class Thread(discord.Thread):
    def __init__(self, name, log):
        self.name, self.log = name, log

    async def send(self, content=None, embed=None, **k):
        self.log.append(("thread " + self.name, embed.title if embed else content))
        return Message(self, self.log)


class Message:
    def __init__(self, channel, log, allowed=True):
        self.channel, self.log, self.allowed = channel, log, allowed

    async def delete(self):
        self.log.append(("note deleted",))

    async def create_thread(self, name, auto_archive_duration):
        if not self.allowed:
            raise discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "Missing Permissions")
        self.log.append(("create thread", name, auto_archive_duration))
        return Thread(name, self.log)


class Channel:
    def __init__(self, log, allowed=True):
        self.log, self.allowed = log, allowed

    async def send(self, content=None, embed=None, **k):
        self.log.append(("channel", embed.title, (embed.description or "")[-40:]))
        return Message(self, self.log, self.allowed)


def service(channel):
    return NotificationService(types.SimpleNamespace(get_channel=lambda _id: channel))


async def main():
    log = []
    sent = await service(Channel(log)).info("Weekly summary", "Since today.", fields=[("Disks", "ok", False)], thread_name="Weekly summary 2026-12-06")
    print("== thread allowed ==")
    for entry in log:
        print("  ", entry)
    print("  returned message is in the thread:", isinstance(sent.channel, discord.Thread))

    log.clear()
    sent = await service(Channel(log, allowed=False)).info("Weekly summary", "Since today.", thread_name="Weekly summary 2026-12-06")
    print("== no permission for threads ==")
    for entry in log:
        print("  ", entry)
    print("  returned message is in the channel:", isinstance(sent.channel, Channel))

    log.clear()
    await service(Channel(log)).info("Other alert", "text")
    print("== no thread requested ==", [e[0] for e in log])

    log.clear()
    monitor = WeeklySummaryMonitor.__new__(WeeklySummaryMonitor)
    monitor.overflow = [("Torrents", ["a", "b"])]
    thread = Thread("Weekly summary 2026-12-06", log)
    await monitor._post_full_lists(Message(thread, log), datetime(2026, 12, 6))
    print("== full list goes to the same thread ==", [e[0] for e in log])

asyncio.run(main())
