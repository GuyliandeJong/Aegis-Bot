"""Replies to commands remove themselves (utils/replies.py): real discord.py gateway events and requests against a fake Discord API, with a short delay."""
import asyncio
import json
import logging
import os
import sys
import types

import aiohttp
from aiohttp import web

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
PORT = 18204
import discord
from discord.ext import commands
from discord.webhook import async_ as webhook_async
import isolate  # state files go to a temporary folder
from utils import open_messages, replies

BASE = f"http://127.0.0.1:{PORT}/api"
webhook_async.Route.BASE = BASE; discord.http.Route.BASE = BASE
BOT = {"id": "2", "username": "Aegis-Bot", "discriminator": "0", "avatar": None, "bot": True}
USER = {"id": "7", "username": "tester", "discriminator": "0", "avatar": None, "global_name": "Tester"}
CHANNEL = {"id": "10", "type": 1, "recipients": [USER]}
DELETED = []   # (how, message id)
SHOWN = {}     # interaction token: the reply Discord stored
print("default:", replies.delay(), "seconds")
replies.delay = lambda: DELAY
DELAY = 0.3


def message(mid, flags=0, components=(), answer=True, author=BOT, command=1, channel=10):
    data = {"id": str(mid), "channel_id": str(channel), "author": author, "content": "x", "timestamp": "2026-12-23T10:00:00+00:00", "edited_timestamp": None,
            "tts": False, "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [], "embeds": [], "pinned": False,
            "type": 20 if answer else 0, "components": list(components), "flags": flags}
    if answer:
        data["interaction_metadata"] = {"id": str(command), "type": 2, "user": USER, "authorizing_integration_owners": {}}
    return data


def J(data): return web.Response(body=json.dumps(data).encode(), headers={"Content-Type": "application/json"})


async def callback(request):
    body = await request.json(); mid = int(request.match_info["id"])
    data = body.get("data") or {}
    SHOWN[request.match_info["token"]] = message(mid, data.get("flags") or 0, data.get("components") or [])
    return J({"interaction": {"id": str(mid), "type": 2, "response_message_id": str(mid)}, "resource": {"type": body["type"], "message": SHOWN[request.match_info["token"]]}})


async def original(request): return J(SHOWN[request.match_info["token"]])


async def delete_original(request):
    DELETED.append(("token", int(SHOWN[request.match_info["token"]]["id"]))); return web.Response(status=204)


async def delete_public(request):
    DELETED.append(("channel", int(request.match_info["mid"]))); return web.Response(status=204)


class Panel(open_messages.ExpiringView):
    def __init__(self, timeout=60):
        super().__init__(timeout=timeout); self.add_item(discord.ui.Button(label="Go"))


class Slow(Panel):
    def __init__(self):
        super().__init__(); self.children[0].callback = self.press
    async def press(self, interaction): self.stop(); await GO.wait()


async def main():
    global GO
    GO = asyncio.Event()
    app = web.Application(); app.add_routes([
        web.post("/api/interactions/{id}/{token}/callback", callback), web.get("/api/webhooks/{app}/{token}/messages/@original", original),
        web.delete("/api/webhooks/{app}/{token}/messages/@original", delete_original), web.delete("/api/channels/10/messages/{mid}", delete_public)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    bot = commands.Bot(command_prefix=commands.when_mentioned, intents=discord.Intents.default())
    await bot._async_setup_hook()
    session = aiohttp.ClientSession(); bot.http._HTTPClient__session = session; bot.http._global_over = asyncio.Event(); bot.http._global_over.set()
    state = bot._connection; state.user = discord.ClientUser(state=state, data=BOT)
    state._add_private_channel(discord.DMChannel(me=state.user, state=state, data=CHANNEL))
    replies.listen(bot)
    VIEW = {}

    @bot.tree.command(name="private", description="x")
    async def private(interaction): await interaction.response.send_message("x", ephemeral=True)

    @bot.tree.command(name="buttons", description="x")
    async def buttons(interaction):
        VIEW["it"] = Panel(); await interaction.response.send_message("x", view=VIEW["it"], ephemeral=True)

    # Discord's ids carry the time: a small one is long past its 15 minutes.
    now = discord.utils.time_snowflake(discord.utils.utcnow())

    @bot.tree.command(name="slow", description="x")
    async def slow(interaction): await GO.wait()

    async def settle(seconds=0.05): await asyncio.sleep(seconds)
    async def swept(seconds=0.0):
        await settle(seconds); DELETED.clear(); await replies.sweep(bot); return list(DELETED)

    def run(name, mid):
        state.parse_interaction_create({"id": str(mid), "application_id": "99", "type": 2, "token": f"t{mid}", "version": 1, "channel_id": "10", "channel": CHANNEL, "user": USER,
            "data": {"id": "3", "name": name, "type": 1}, "entitlements": [], "authorizing_integration_owners": {}, "context": 1, "attachment_size_limit": 1, "locale": "en-US"})

    try:
        state.parse_message_create(message(100)); state.parse_message_create(message(101, answer=False)); state.parse_message_create(message(102, author=USER))
        await settle()
        print("tracked: the reply only:", list(replies._load()) == [100])
        print("before the delay:", await swept(), "| after:", await swept(0.35))

        state.parse_message_create(message(110, flags=128)); print("still thinking:", await swept(0.35))
        state.parse_message_update(message(110)); await settle()
        print("filled in: right away:", await swept(), "| after:", await swept(0.35))

        state.parse_message_create(message(120)); await settle(0.2); state.parse_message_update(message(120))
        print("changed half-way: at the first time:", await swept(0.15), "| after:", await swept(0.3))

        state.parse_message_create(message(130)); await settle(); view = Panel()
        view.message = types.SimpleNamespace(id=130, channel=types.SimpleNamespace(id=10), flags=None)
        print("buttons live:", await swept(0.35)); view.stop(); await settle()
        print("buttons done: right away:", await swept(), "| after:", await swept(0.35))

        state.parse_message_create(message(140)); await settle()
        fake = types.SimpleNamespace(id=140, channel=types.SimpleNamespace(id=10))
        open_messages.remember(fake, note="own note", owner="transfer"); print("download running:", await swept(0.35))
        open_messages.forget(fake, "transfer")
        print("download done:", await swept(0.35))

        state.parse_message_create(message(150)); await settle(); fake.id = 150; replies.keep(fake)
        state.parse_message_update(message(150)); print("kept:", await swept(0.35))
        replies.release(fake); print("released:", await swept(0.35))

        state.parse_message_create(message(160)); await settle(); state.parse_message_delete({"id": "160", "channel_id": "10"}); await settle()
        print("deleted by hand:", await swept(0.35))

        run("private", now); await settle(0.2); print("private reply:", [how for how, _ in await swept(0.35)])
        run("buttons", now + 1); await settle(0.2); print("private with buttons: live:", await swept(0.35), end=" ")
        VIEW["it"].stop(); print("| done:", [how for how, _ in await swept(0.35)])
        run("private", 220); await settle(0.2)
        print("private, token expired:", await swept(0.35), "| forgotten:", 220 not in replies._load())

        # The update overview comes from a webhook; the alert and downloads channels are left alone.
        overview = message(250, answer=False, author={"id": "99", "username": "Updates", "discriminator": "0000", "avatar": None, "bot": True}); overview["webhook_id"] = "99"
        state.parse_message_create(overview); state.parse_message_update(overview); await settle()
        print("update overview, posted and edited: tracked:", 250 in replies._load())
        for name, channel in (("TORRENT_CHANNEL_ID", 20), ("ALERT_CHANNEL_ID", 30)):
            os.environ[name] = str(channel)
            state._add_private_channel(discord.DMChannel(me=state.user, state=state, data={**CHANNEL, "id": str(channel), "recipients": [{**USER, "id": str(channel)}]}))
            state.parse_message_create(message(240 + channel, channel=channel)); state.parse_message_create(message(241 + channel)); await settle()
            print(f"{name}: tracked:", 240 + channel in replies._load(), "| removed:", await swept(0.35))

        # Work that goes on after the reply changed, longer than the delay.
        cid = now + 3; run("slow", cid); await settle(0.1)
        state.parse_message_create(message(230, flags=128, command=cid)); state.parse_message_update(message(230, command=cid)); await settle()
        print("command still working:", await swept(0.35), end=" ")
        GO.set(); await settle(0.1); print("| done:", await swept(0.35))
        GO.clear(); state.parse_message_create(message(240)); await settle(); view = Slow()
        state.store_view(view, 240)
        state.parse_interaction_create({"id": str(now + 4), "application_id": "99", "type": 3, "token": "press", "version": 1, "channel_id": "10", "channel": CHANNEL, "user": USER,
            "message": message(240), "data": {"custom_id": view.children[0].custom_id, "component_type": 2}, "entitlements": [], "authorizing_integration_owners": {}, "context": 1,
            "attachment_size_limit": 1, "locale": "en-US"})
        await settle(0.1); print("press still working: view stopped:", view.is_finished(), await swept(0.35), end=" ")
        GO.set(); await settle(); print("| done:", await swept(0.35))

        # A watchlist notification: the bot posted it by itself, until its button turns it into a search.
        from modules.torrents.torrent.watchlist import WatchlistFoundView
        bot.get_cog = lambda name: types.SimpleNamespace(_search=searched)
        async def searched(interaction, query, category): await interaction.response.defer(); await GO.wait()
        for number, (mid, channel) in enumerate(((260, 10), (261, 20))):
            GO.clear(); found = message(mid, answer=False, channel=channel); state.parse_message_create(found); await settle()
            view = WatchlistFoundView(bot, {"id": "a", "query": "Some Film", "category": "Movies", "user_id": "7"}); state.store_view(view, mid)
            before = await swept(0.35)
            state.parse_interaction_create({"id": str(now + 10 + number), "application_id": "99", "type": 3, "token": f"found{mid}", "version": 1, "channel_id": str(channel), "channel": {**CHANNEL, "id": str(channel)}, "user": USER,
                "message": found, "data": {"custom_id": view.children[0].custom_id, "component_type": 2}, "entitlements": [], "authorizing_integration_owners": {}, "context": 1,
                "attachment_size_limit": 1, "locale": "en-US"})
            await settle(0.1); during = await swept(0.35); GO.set(); await settle()
            print("watchlist notification in the", "commands" if channel == 10 else "downloads", "channel: not pressed:", before, "| searching:", during, "| done:", await swept(0.35))

        # A restart: the memory is gone, the file is not.
        for mid in (300, 301): state.parse_message_create(message(mid))
        run("private", now + 2); await settle(0.2)
        fake.id = 301; open_messages.remember(fake, note="own note", owner="transfer")
        replies._load()[303] = {**replies._load()[300], "channel_id": 20}; replies._load()[304] = {**replies._load()[300], "channel_id": 30}; replies._save()
        replies._replies = None; replies._load()
        print("restart: on disk:", sorted(replies._load()))
        replies.SWEEP_SECONDS = 0.05; DELETED.clear(); replies.start(bot); await settle(0.5)
        print("restart: removed:", DELETED, "| cut-off download, downloads and alert channel stay")

        global DELAY
        DELAY = 0; state.parse_message_create(message(400)); await settle()
        print("switched off, tracked:", list(replies._load()))
    finally:
        await session.close(); await runner.cleanup()


asyncio.run(main())
