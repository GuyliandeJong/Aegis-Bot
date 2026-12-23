"""The Seen button (utils/seen.py): real discord.py button presses against a fake Discord API, after a restart, beside an alert's own buttons, and once those have ended."""
import asyncio
import json
import logging
import sys
import types

import aiohttp
from aiohttp import web

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, ALERT_COOLDOWN=0); sys.modules["config.settings"] = c
PORT = 18205
import discord
from discord.ext import commands
from discord.webhook import async_ as webhook_async
from core import open_alerts
from core.notification_service import NotificationService
import isolate  # state files go to a temporary folder
from utils import open_messages, seen

BASE = f"http://127.0.0.1:{PORT}/api"
webhook_async.Route.BASE = BASE; discord.http.Route.BASE = BASE
BOT = {"id": "2", "username": "Aegis-Bot", "discriminator": "0", "avatar": None, "bot": True}
USER = {"id": "7", "username": "tester", "discriminator": "0", "avatar": None, "global_name": "Tester"}
POSTED = {}    # message id: its data
REPLIES = []   # private answers
IDS = iter(range(100, 1000))


def J(data): return web.Response(body=json.dumps(data).encode(), headers={"Content-Type": "application/json"})


async def send(request):
    body = await request.json(); mid = next(IDS)
    POSTED[mid] = {"id": str(mid), "channel_id": request.match_info["ch"], "author": BOT, "content": body.get("content") or "", "timestamp": "2026-12-23T10:00:00+00:00", "edited_timestamp": None,
                   "tts": False, "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [], "embeds": body.get("embeds") or [], "pinned": False, "type": 0,
                   "components": body.get("components") or [], "flags": 0}
    return J(POSTED[mid])


async def edit(request):
    mid = int(request.match_info["mid"])
    if mid not in POSTED: return web.Response(status=404, body=b'{"code": 10008, "message": "Unknown Message"}', headers={"Content-Type": "application/json"})
    POSTED[mid].update({k: v for k, v in (await request.json()).items() if k in ("content", "embeds", "components")}); return J(POSTED[mid])


async def delete(request): POSTED.pop(int(request.match_info["mid"]), None); return web.Response(status=204)


async def callback(request):
    body = await request.json()
    if body["type"] == 4: REPLIES.append(body["data"]["content"])
    return J({"interaction": {"id": "1", "type": 3}, "resource": {"type": body["type"]}})


def labels(mid): return [i.get("label") for row in POSTED[mid]["components"] for i in row["components"]] if mid in POSTED else "removed"


class Own(open_messages.ExpiringView):
    def __init__(self, timeout=60):
        super().__init__(timeout=timeout); self.add_item(discord.ui.Button(label="Go", custom_id="own"))


def new_bot(session):
    bot = commands.Bot(command_prefix=commands.when_mentioned, intents=discord.Intents.default())
    bot.http._HTTPClient__session = session; bot.http._global_over = asyncio.Event(); bot.http._global_over.set()
    state = bot._connection; state.user = discord.ClientUser(state=state, data=BOT)
    guild = discord.Guild(state=state, data={"id": "5", "name": "g", "owner_id": "1", "roles": [{"id": "5", "name": "@everyone", "permissions": "0", "position": 0, "color": 0, "hoist": False, "managed": False, "mentionable": False},
        {"id": "6", "name": "admins", "permissions": "8", "position": 1, "color": 0, "hoist": False, "managed": False, "mentionable": False}],
        "channels": [{"id": str(i), "type": 0, "name": f"c{i}", "position": 0, "permission_overwrites": []} for i in (10, 20)]})
    state._add_guild(guild)
    seen.listen(bot)
    return bot, state


async def press(state, mid, custom_id=seen.CUSTOM_ID, admin=True):
    state.parse_interaction_create({"id": str(discord.utils.time_snowflake(discord.utils.utcnow())), "application_id": "99", "type": 3, "token": "t", "version": 1, "channel_id": "10", "guild_id": "5",
        "channel": {"id": "10", "type": 0, "name": "c10", "position": 0, "permission_overwrites": [], "guild_id": "5"}, "message": POSTED[mid],
        "member": {"user": USER, "roles": ["6"] if admin else [], "joined_at": "2026-01-01T00:00:00+00:00", "deaf": False, "mute": False, "flags": 0, "permissions": "8" if admin else "0"},
        "data": {"custom_id": custom_id, "component_type": 2}, "entitlements": [], "authorizing_integration_owners": {}, "context": 0, "attachment_size_limit": 1, "locale": "en-US"})
    await asyncio.sleep(0.15)


async def main():
    app = web.Application(); app.add_routes([
        web.post("/api/channels/{ch}/messages", send), web.patch("/api/channels/{ch}/messages/{mid}", edit), web.delete("/api/channels/{ch}/messages/{mid}", delete),
        web.post("/api/interactions/{id}/{token}/callback", callback)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    session = aiohttp.ClientSession()
    try:
        bot, state = new_bot(session)
        service = NotificationService(bot)

        first = await service.warning(title="Disk", description="d")
        print("alert:", labels(first.id), "| kept in memory per message:", first.id in state._view_store._views)
        await press(state, first.id, admin=False); print("not an administrator:", labels(first.id), "|", REPLIES)
        await press(state, first.id); print("administrator:", labels(first.id))

        downloads = await NotificationService(bot, "20").info(title="Torrent", description="d")
        print("downloads channel:", labels(downloads.id))

        view = Own(); view.message = both = await service.info(title="Offer", description="d", view=view)
        other = await service.info(title="Other", description="d")
        print("alert with its own buttons:", labels(both.id))
        view.stop(); await asyncio.sleep(0.05); await both.edit(view=seen.leftover(both))
        print("own buttons done:", labels(both.id))
        await press(state, both.id); await press(state, other.id)
        print("seen, that one and another:", labels(both.id), labels(other.id))

        view = Own(); view.message = live = await service.info(title="Offer", description="d", view=view)
        await press(state, live.id); print("seen while its own buttons work:", labels(live.id)); view.stop()

        view = Own(timeout=0.1); view.message = old = await service.info(title="Offer", description="d", view=view)
        await asyncio.sleep(0.3); await press(state, old.id); print("own buttons timed out:", labels(old.id))

        # A critical alert and its recovery: the alert changes, a short message follows.
        down = await service.critical(title="WAN Lost", description="d", problem="wan"); before = set(POSTED)
        await service.recovered(title="WAN Back", description="d", resolves="wan"); ping, = set(POSTED) - before
        print("recovered:", POSTED[down.id]["embeds"][0]["title"], labels(down.id), "| short message:", POSTED[ping]["content"].replace(str(down.id), "<alert>"), labels(ping))
        await press(state, ping); print("seen on the short message:", labels(ping), labels(down.id))

        # A restart: a new bot, and only the file knows the open messages.
        view = Own(); view.message = left = await service.info(title="Offer", description="d", view=view)
        plain = await service.critical(title="WAN", description="d"); await asyncio.sleep(0.05)
        bot, state = new_bot(session)
        await open_messages.expire_all(bot)
        print("after a restart:", labels(left.id), labels(plain.id))
        await press(state, left.id); await press(state, plain.id); print("seen:", labels(left.id), labels(plain.id))
    finally:
        await session.close(); await runner.cleanup()


asyncio.run(main())
