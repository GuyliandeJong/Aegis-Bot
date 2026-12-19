"""The torrent panel's Refresh button: it refreshes the information at once, keeps the panel for ten more minutes from the press, answers only the person who opened it, and is disabled when the panel runs out."""
import asyncio
import logging
import sys
import types

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings")
c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, QBITTORRENT_HOST="h", QBITTORRENT_PORT=1, QBITTORRENT_TIMEOUT=5,
                                   QBITTORRENT_USERNAME="u", QBITTORRENT_PASSWORD="p", DISCORD_USER_ID="")
sys.modules["config.settings"] = c

import discord
import modules.torrents.qbittorrent_service as QS
from modules.torrents.torrent.views.control_view import TorrentControlView
import modules.torrents.torrent_panels as TP
import isolate  # state files go to a temporary folder

ASKED = []
DONE = {"now": False}


async def get_torrent_info(self, torrent_hash):
    ASKED.append(torrent_hash)
    if DONE["now"]:
        return [{"hash": torrent_hash, "name": "Planet.Zoo.2", "state": "stalledUP", "progress": 1.0}]
    return [{"hash": torrent_hash, "name": "Planet.Zoo.2", "state": "downloading", "progress": 0.4}]


async def close(self): pass


QS.QBittorrentService.get_torrent_info = get_torrent_info
QS.QBittorrentService.close = close


GONE = []


class Channel:
    id = 55
    def get_partial_message(self, message_id):
        async def delete(): GONE.append(message_id)
        return types.SimpleNamespace(delete=delete)


class Message:
    _ids = iter(range(700, 800))
    def __init__(self):
        self.edits = []; self.id = next(Message._ids); self.channel = Channel()
    async def edit(self, **k): self.edits.append(k)
    async def delete(self): GONE.append(self.id)


class Cog:
    def _build_info_embed(self, interaction, torrent): return discord.Embed(title="info")


class Interaction:
    def __init__(self, user_id):
        self.user = types.SimpleNamespace(id=user_id)
        self.said = []
        self.response = types.SimpleNamespace(defer=self._defer, send_message=self._send)
    async def _defer(self, **k): self.said.append("defer")
    async def _send(self, text, **k): self.said.append(text)


async def main():
    view = TorrentControlView(owner_id=7, torrent_hash="abc", torrent_name="Planet.Zoo.2", torrent_cog=Cog())
    view.message = Message()
    refresh = view.refresh_button
    print("button:", refresh.label, "| row", refresh.row, "| in the panel:", refresh in view.children, "| buttons in all:", len(view.children))
    print("timeout before:", view.timeout)

    other = Interaction(8)
    await view._refresh_now(other)
    print("someone else presses:", other.said[0][:40], "| timeout:", view.timeout, "| asked qBittorrent:", len(ASKED))

    mine = Interaction(7)
    await view._refresh_now(mine)
    print("the owner presses:", mine.said, "| timeout:", view.timeout, "| asked qBittorrent:", len(ASKED), "| message edited:", len(view.message.edits), "| embed:", view.message.edits[0]["embed"].title)
    print("automatic refresh running:", view.refresh_task is not None and not view.refresh_task.done())

    await view.on_timeout()
    print("when the panel runs out, Refresh is disabled:", refresh.disabled, "| all disabled:", all(item.disabled for item in view.children))

    print("== the panel goes away when the torrent is done ==")
    bot = types.SimpleNamespace(get_channel=lambda cid: Channel())
    watching = TorrentControlView(owner_id=7, torrent_hash="AbC123", torrent_name="Planet.Zoo.2", torrent=None, torrent_cog=Cog())
    watching.message = Message(); watching.start_refresh()
    print("  a download in progress is recorded:", "abc123" in TP._load(), "| was downloading:", watching.was_downloading)
    reading = TorrentControlView(owner_id=7, torrent_hash="done1", torrent_name="Old", torrent={"hash": "done1", "name": "Old", "state": "stalledUP", "progress": 1.0}, torrent_cog=Cog())
    reading.message = Message(); reading.start_refresh()
    print("  a finished torrent is not recorded:", "done1" not in TP._load())
    watching.refresh_task.cancel(); reading.refresh_task.cancel()

    GONE.clear()
    print("  monitor sees it complete -> panels deleted:", await TP.remove(bot, "ABC123"), "| ids:", len(GONE), "| recorded again:", "abc123" in TP._load())
    print("  a second time:", await TP.remove(bot, "abc123"), "| not recorded at all:", await TP.remove(bot, "nope"))

    import os
    os.environ["TORRENT_INFO_REMOVE_WHEN_DONE"] = "false"
    kept = TorrentControlView(owner_id=7, torrent_hash="keep9", torrent_name="K", torrent=None, torrent_cog=Cog())
    kept.message = Message(); kept.start_refresh(); kept.refresh_task.cancel(); GONE.clear()
    print("  switched off:", await TP.remove(bot, "keep9"), "| nothing deleted:", GONE == [], "| entry dropped:", "keep9" not in TP._load())
    del os.environ["TORRENT_INFO_REMOVE_WHEN_DONE"]

    print("== while the view is still alive ==")
    live = TorrentControlView(owner_id=7, torrent_hash="live7", torrent_name="Planet.Zoo.2", torrent=None, torrent_cog=Cog())
    live.REFRESH_INTERVAL = 0.01; live.message = Message(); GONE.clear(); DONE["now"] = True
    live.start_refresh()
    for _ in range(100):
        if live.is_finished(): break
        await asyncio.sleep(0.01)
    print("  completed in front of the panel -> deleted:", len(GONE), "| view stopped:", live.is_finished(), "| not recorded any more:", "live7" not in TP._load())
    DONE["now"] = False


asyncio.run(main())
