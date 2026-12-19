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
import isolate  # state files go to a temporary folder

ASKED = []


async def get_torrent_info(self, torrent_hash):
    ASKED.append(torrent_hash)
    return [{"hash": torrent_hash, "name": "Planet.Zoo.2", "state": "downloading", "progress": 0.4}]


async def close(self): pass


QS.QBittorrentService.get_torrent_info = get_torrent_info
QS.QBittorrentService.close = close


class Message:
    def __init__(self): self.edits = []
    async def edit(self, **k): self.edits.append(k)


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


asyncio.run(main())
