"""The reboot alert (modules/reboots): real discord.py events and requests against a fake Discord that hides the text of other apps' messages from the bot, as the real one does without the message content intent."""
import asyncio
import json
import logging
import os
import sys
import types
from datetime import datetime, timezone

import aiohttp
from aiohttp import web

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_COOLDOWN=0); sys.modules["config.settings"] = c
PORT = 18208
import discord
from discord.ext import commands
from discord.webhook import async_ as webhook_async
import isolate
from modules.reboots import reboot_monitor as RM

BASE = f"http://127.0.0.1:{PORT}/api"
webhook_async.Route.BASE = BASE; discord.http.Route.BASE = BASE
HOOK, OTHER, TOKEN = 123456789012345678, 223456789012345678, "t" * 64
URL = f"https://discord.com/api/webhooks/{HOOK}/{TOKEN}"
os.environ["REBOOT_WEBHOOK_URL"] = URL; os.environ.pop("REBOOT_TEXT", None)
RM.RebootMonitor.STATE_FILE = isolate.DATA / "reboots.json"
CLOCK = [1_800_000_000.0]
RM.RebootMonitor._now = staticmethod(lambda: CLOCK[0])
MESSAGES = {}   # id: message, as the webhook sees it
FAIL = {"history": 0}
BURIED = set()  # too old for the history the bot asks for


def stamp(moment): return datetime.fromtimestamp(moment, timezone.utc).isoformat()


def put(mid, text, name="Ansible Updates", hook=HOOK, edited=True):
    MESSAGES[mid] = {"id": str(mid), "channel_id": "10", "webhook_id": str(hook), "author": {"id": str(hook), "username": name, "discriminator": "0000", "avatar": None, "bot": True}, "content": "",
        "timestamp": stamp(1_790_000_000), "edited_timestamp": stamp(CLOCK[0]) if edited else None, "tts": False, "mention_everyone": False, "mentions": [], "mention_roles": [], "attachments": [],
        "embeds": [{"type": "rich", "title": "Updaterun afgerond", "description": text}], "pinned": False, "type": 0, "components": [], "flags": 0}
    return MESSAGES[mid]


def J(data, status=200): return web.Response(body=json.dumps(data).encode(), status=status, headers={"Content-Type": "application/json"})


def hidden(data): return {**data, "content": "", "embeds": []}


async def hook(request): return J({"id": str(HOOK), "type": 1, "channel_id": "10", "token": TOKEN, "name": "Ansible", "avatar": None})
async def hook_message(request):
    data = MESSAGES.get(int(request.match_info["mid"]))
    return J(data) if data and data["webhook_id"] == str(HOOK) else J({"message": "Unknown Message", "code": 10008}, status=404)
async def history(request):
    if FAIL["history"]: return J({"message": "Missing Access", "code": 50001}, status=FAIL["history"])
    return J([hidden(d) for mid, d in sorted(MESSAGES.items(), reverse=True) if mid not in BURIED])


class Notes:
    def __init__(s, bot): s.bot = bot; s.sent = []
    def __getattr__(s, level):
        async def send(title, description="", **k): s.sent.append((level, title, description, k.get("problem") or k.get("resolves")))
        return send
    def take(s):
        found, s.sent = [x[:2] for x in s.sent], []; return found


RUN = "✅ **Systeemupdates - Debian/Ubuntu**\n➖ Niets te doen (1)\n{}\n\n🏁 **Updaterun afgerond** (v3.2.2) — 28 hosts verwerkt."


async def main():
    print("== the line ==")
    for line in ("🔄 Herstart nodig: web", "🔄 **Herstart nodig:** web, db", "- Reboot required: web", "Herstart nodig", "Herstart nodig: geen", "Herstart nodig: 0", "Geen herstart nodig", "➖ Niets te doen (1)", "Herstart nodig (2): `web`, my_host", ":repeat: Herstart nodig: web", "<:again:123456789012345678> Herstart nodig: web"):
        print(f"{line}: {RM.hosts_in(line)}")

    for name, value in (("Herstart nodig", "web, db"), ("Systeemupdates", "Herstart nodig: web\nNiets te doen")):
        embed = discord.Embed(title="Run"); embed.add_field(name=name, value=value)
        print(f"field {name}:", RM.hosts_in(RM.text_of(types.SimpleNamespace(content="", embeds=[embed]))))

    app = web.Application(); app.add_routes([web.get("/api/webhooks/{id}/{token}", hook), web.get("/api/webhooks/{id}/{token}/messages/{mid}", hook_message), web.get("/api/channels/10/messages", history)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    bot = commands.Bot(command_prefix=commands.when_mentioned, intents=discord.Intents.default()); await bot._async_setup_hook()
    session = aiohttp.ClientSession(); bot.http._HTTPClient__session = session; bot.http._global_over = asyncio.Event(); bot.http._global_over.set()
    state = bot._connection; state.user = discord.ClientUser(state=state, data={"id": "2", "username": "Aegis-Bot", "discriminator": "0", "avatar": None, "bot": True})
    state._add_private_channel(discord.DMChannel(me=state.user, state=state, data={"id": "10", "type": 1, "recipients": [{"id": "7", "username": "t", "discriminator": "0", "avatar": None}]}))
    notes = Notes(bot); monitor = RM.RebootMonitor(notes)

    async def later(seconds): CLOCK[0] += seconds; await monitor.check(); return notes.take()
    async def edit(data):
        for old in [x for x in bot.extra_events.get("on_raw_message_edit", []) if x.__self__ is not monitor]: bot.remove_listener(old, "on_raw_message_edit")
        state.parse_message_update(hidden(data)); await asyncio.sleep(0.02)

    try:
        print("== edits ==")
        put(500, RUN.format("🔄 Herstart nodig: web"), edited=False); put(600, "🔄 Updated\nRestart", name="Aegis-Updates")
        print("first start, an old run asks for a reboot:", await later(0))
        put(600, "🔄 Updated\nRestart", name="Aegis-Updates"); monitor = RM.RebootMonitor(notes); await edit(MESSAGES[600]); print("restart by an update that edits its own message on the webhook:", await later(61))
        CLOCK[0] += 60; put(500, RUN.format("🔄 Herstart nodig: web")); await edit(MESSAGES[500]); CLOCK[0] += 61; await monitor.check(); print("next run, same host:", notes.sent); notes.take()
        put(500, RUN.format("🔄 Herstart nodig: web, db")); await edit(MESSAGES[500])
        print("edited: after 30 s:", await later(30), end=" ")
        CLOCK[0] += 31; await monitor.check(); print("| after 60 s:", notes.sent); notes.take()
        CLOCK[0] += 3600; put(500, RUN.format("🔄 Herstart nodig: web, db")); await edit(MESSAGES[500]); print("same hosts, next run an hour later:", await later(61))
        print("nothing edited for 12 hours after that:", await later(12 * 3600))
        put(500, RUN.format("🔄 Herstart nodig: web, db")); await edit(MESSAGES[500]); print("same hosts, run after 12 hours:", await later(61))
        put(600, "🔄 Updated\nRestart", name="Aegis-Updates"); await edit(MESSAGES[600]); print("another name on the webhook edited:", await later(61))
        put(700, "Herstart nodig: spoof", hook=OTHER); due = monitor.due; await edit(MESSAGES[700]); print("another webhook: ignored:", monitor.due == due, await later(3601))
        BURIED.add(500); put(500, RUN.format("🔄 Herstart nodig: old")); print("edited unseen, message no longer in the history, hourly read:", await later(3601))
        monitor = RM.RebootMonitor(notes); print("restart, nothing new:", await later(0))
        put(500, RUN.format("➖ Geen")); await edit(MESSAGES[500]); await monitor.on_edit(types.SimpleNamespace(data={"webhook_id": str(HOOK)}, message_id=500)); print("no reboot any more:", await later(61), "| again:", await later(3601))

        for first in ("➖ Niets te doen", "🔄 Herstart nodig: web"):
            RM.RebootMonitor.STATE_FILE.unlink(); CLOCK[0] += 60; put(500, RUN.format(first)); monitor = RM.RebootMonitor(notes); await monitor.check()
            CLOCK[0] += 60; put(500, RUN.format("🔄 Herstart nodig: new")); await edit(MESSAGES[500]); print("new install with", repr(first[2:]), "then a run that names another host:", await later(61))

        print("== not readable ==")
        FAIL["history"] = 403; out = [await later(3601)] + [await later(301) for _ in range(4)]; print("no access:", out)
        FAIL["history"] = 0; print("readable again:", await later(301))
        os.environ["REBOOT_WEBHOOK_URL"] = "nonsense"; monitor.due = 0
        for _ in range(3): monitor.due = 0; await monitor.check()
        print("wrong url:", [n[2].splitlines()[0] for n in notes.sent], "| an event with it:", await monitor.on_edit(types.SimpleNamespace(data={"webhook_id": "1"}, message_id=1)))
        print("the url in the state file or an alert:", TOKEN in RM.RebootMonitor.STATE_FILE.read_text() or any(TOKEN in str(n) for n in notes.sent))
    finally:
        await session.close(); await runner.cleanup()


asyncio.run(main())
