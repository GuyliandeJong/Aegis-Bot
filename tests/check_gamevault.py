"""GameVault against a local fake server: the API key sent (and not on /status), recent, search with title matches first, counts, refused keys, timeouts and bad answers, re-indexing with empty bodies, the new game alert (first check silent, listing, ten at most, off switch, server down, restart), and the /gamevault commands."""
import asyncio
import logging
import os
import sys
import types
from datetime import datetime, timedelta, timezone

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith("GAMEVAULT_")]:
    del os.environ[name]  # the container's real .env must not change the defaults
PORT, CLOSED = 18210, 18211
os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{PORT}/"
os.environ["GAMEVAULT_API_KEY"] = "admin-key"

import modules.gamevault.gamevault_service as GS
import modules.gamevault.library_monitor as LM
import modules.gamevault.checks as GC
import modules.gamevault.commands.gamevault as GCmd
import isolate  # state files go to a temporary folder

LM.LibraryMonitor.STATE_FILE = isolate.DATA / "gamevault_state.json"

KEYS = {"admin-key": "admin", "guest-key": "guest"}
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def game(number, title, minutes_ago, version="", size="1073741824", early=False, metadata_title=None):
    stamp = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    item = {"id": number, "title": title, "version": version or None, "size": size, "created_at": stamp, "early_access": early, "description": f"about {title}"}
    if metadata_title:
        item["metadata"] = {"title": metadata_title}
    return item


GAMES = []
SEEN = []
STATE = {"status": "HEALTHY", "odd": False, "slow": 0, "pending": []}


def role(request):
    return KEYS.get(request.headers.get("X-Api-Key", ""))


async def status(request):
    SEEN.append(("status", dict(request.query), "X-Api-Key" in request.headers))
    return web.json_response({"status": STATE["status"], "version": "17.2.0", "uptime": 5})


async def games_list(request):
    SEEN.append(("games", dict(request.query), request.headers.get("X-Api-Key")))
    if role(request) is None:
        return web.Response(status=401)
    if STATE["odd"]:
        return web.json_response({"hello": "world"})
    items = list(GAMES)
    text = request.query.get("search")
    if text:
        items = [g for g in items if text.lower() in g["title"].lower() or text.lower() in g["description"].lower()]
    if request.query.get("sortBy") == "created_at:DESC":
        items.sort(key=lambda g: g["created_at"], reverse=True)
    elif request.query.get("sortBy") == "sort_title:ASC":
        items.sort(key=lambda g: g["title"])
    limit = int(request.query.get("limit", "100"))
    return web.json_response({"data": items[:limit], "meta": {"totalItems": len(items), "itemsPerPage": limit}})


async def reindex(request):
    SEEN.append(("reindex", dict(request.query), request.headers.get("X-Api-Key")))
    if role(request) is None:
        return web.Response(status=401)
    if role(request) != "admin":
        return web.Response(status=403)
    if STATE["slow"]:
        await asyncio.sleep(STATE["slow"])
    GAMES.extend(STATE["pending"]); STATE["pending"] = []
    return web.Response(status=200)  # like the real server: no body


async def garbage(request):
    return web.Response(status=200, text="this is not json")


async def slow(request):
    await asyncio.sleep(3)
    return web.json_response({})


async def server_error(request):
    return web.Response(status=500)


class Notes:
    def __init__(s): s.sent = []
    def __getattr__(s, level):
        async def send(title, description="", **k): s.sent.append((level, title, description))
        return send


class Interaction:
    def __init__(self, admin=True):
        self.user = types.SimpleNamespace(id=1, display_name="t", display_avatar=types.SimpleNamespace(url="https://cdn.example.test/a.png"),
                                          guild_permissions=types.SimpleNamespace(administrator=admin))
        self.log = []
        self.response = types.SimpleNamespace(defer=self._defer, send_message=self._send)
        self.followup = types.SimpleNamespace(send=self._follow)
    async def _defer(self, **k): self.log.append(("defer", k.get("ephemeral")))
    async def _send(self, content=None, **k): self.log.append(("send", content, k.get("ephemeral")))
    async def _follow(self, content=None, **k): self.log.append(("follow", content, k.get("embed"), k.get("ephemeral")))


def flat(embed):
    fields = " | ".join(f"{f.name}: {f.value}" for f in embed.fields)
    return f"{embed.title} || {(embed.description or '').replace(chr(10), ' / ')}" + (f" || {fields}" if fields else "")


def titles(notes): return [(level, title) for level, title, _ in notes.sent]


async def main():
    app = web.Application()
    app.add_routes([web.get("/api/status", status), web.get("/api/games", games_list), web.put("/api/games/reindex", reindex),
                    web.get("/api/garbage", garbage), web.get("/api/slow", slow), web.get("/api/broken", server_error)])
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", PORT).start()
    try:
        GAMES.extend([game(1, "Hades II", 600, "v1.0", "21474836480"), game(2, "Celeste", 300, "v1.4.0.0", "223346688", metadata_title="Celeste (Classic)"),
                      game(3, "Hollow Knight", 120, "", "9663676416", early=True)])
        service = GS.GameVaultService()

        print("== settings ==")
        print("  configured:", service.configured, "| url without the trailing slash:", service.url)
        saved = os.environ.pop("GAMEVAULT_API_KEY")
        print("  no key -> configured:", GS.GameVaultService().configured)
        os.environ["GAMEVAULT_API_KEY"] = saved

        print("\n== status ==")
        s = await service.status()
        print("  answer:", s["status"], s["version"], "| key sent to /status:", SEEN[-1][2])

        print("\n== the library ==")
        print("  count:", await service.count(), "| asked:", SEEN[-1][1], "| key:", SEEN[-1][2])
        recent = await service.recent(2)
        print("  recent 2:", [(g["title"], g["version"], g["size"], g["early_access"]) for g in recent], "| asked:", SEEN[-1][1])
        print("  added is an aware time:", recent[0]["added"].tzinfo is not None, "| newest first:", recent[0]["added"] > recent[1]["added"])
        print("  title from the metadata when there is one:", [g["title"] for g in await service.recent(10)])
        print("  a game with missing fields:", GS.game_summary({"id": 9}), "| a size that is not a number:", GS.game_summary({"size": "big"})["size"])

        print("\n== search ==")
        found, total = await service.search("hollow", 5)
        print("  hollow ->", [g["title"] for g in found], "| total:", total, "| asked:", SEEN[-1][1])
        GAMES.append(game(4, "Dark Souls", 50)); GAMES[-1]["description"] = "a hollow world"
        found, total = await service.search("hollow", 5)
        print("  a description match comes after the title match:", [g["title"] for g in found], "| total:", total)
        found, total = await service.search("hollow", 1)
        print("  limit 1:", [g["title"] for g in found], "| total:", total)
        GAMES.pop()
        print("  nothing found:", await service.search("zzz", 5))

        print("\n== errors ==")
        for label, key in (("a key the server does not know", "wrong"),):
            os.environ["GAMEVAULT_API_KEY"] = key
            try: await GS.GameVaultService().count()
            except GS.GameVaultError as ex: print(f"  {label} ->", ex)
        os.environ["GAMEVAULT_API_KEY"] = "guest-key"
        try: await GS.GameVaultService().reindex()
        except GS.GameVaultError as ex: print("  a guest re-indexing ->", ex)
        os.environ["GAMEVAULT_API_KEY"] = "admin-key"
        for path in ("/broken", "/garbage"):
            try: await service._request("GET", path)
            except GS.GameVaultError as ex: print(f"  {path} ->", ex)
        try: await service._request("GET", "/slow", timeout=1)
        except GS.GameVaultError as ex: print("  slow ->", ex)
        STATE["odd"] = True
        try: await service.count()
        except GS.GameVaultError as ex: print("  an answer in another shape ->", ex)
        STATE["odd"] = False
        os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{CLOSED}"
        try: await GS.GameVaultService().status()
        except GS.GameVaultError as ex: print("  nothing listening ->", ex)
        os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{PORT}/"

        print("\n== re-index ==")
        STATE["pending"] = [game(5, "Balatro", 5, "v1.0.1"), game(6, "Pizza Tower", 4)]
        print("  before and after (the server answers with no body):", await service.reindex())
        print("  asked as:", SEEN[[i for i, s in enumerate(SEEN) if s[0] == "reindex"][-1]][2])
        print("  nothing new:", await service.reindex())
        STATE["slow"] = 3; GS.GameVaultService.REINDEX_TIMEOUT = 1
        try: await service.reindex()
        except GS.GameVaultError as ex: print("  a slow re-index ->", ex)
        STATE["slow"] = 0; GS.GameVaultService.REINDEX_TIMEOUT = 300

        print("\n== the startup check ==")
        GAMES.sort(key=lambda g: g["id"])
        coroutines = GC.checks()
        print("  checks:", list(coroutines))
        for coroutine in coroutines.values(): coroutine.close()
        saved = os.environ.pop("GAMEVAULT_API_KEY")
        print("  not set up -> checks:", GC.checks())
        os.environ["GAMEVAULT_API_KEY"] = saved
        await GC._run(); print("  healthy server and a good key: passes")
        STATE["status"] = "UNHEALTHY"
        try: await GC._run()
        except RuntimeError as ex: print("  unhealthy ->", ex)
        STATE["status"] = "HEALTHY"
        os.environ["GAMEVAULT_API_KEY"] = "wrong"
        try: await GC._run()
        except RuntimeError as ex: print("  wrong key ->", str(ex)[:60])
        os.environ["GAMEVAULT_API_KEY"] = "admin-key"

        print("\n== the new game alert ==")
        os.environ.pop("GAMEVAULT_INTERVAL", None)
        notes = Notes(); mon = LM.LibraryMonitor(notes)
        print("  interval:", mon.INTERVAL, "| alert on:", mon.enabled())
        await mon.check(); print("  first check, five games already there ->", titles(notes), "| remembered:", mon.state["newest"] is not None)
        await mon.check(); print("  nothing new ->", titles(notes))
        GAMES.extend([game(7, "Hades", -10, "v1.38", "5368709120"), game(8, "Cuphead", -20)])
        await mon.check(); print("  two new ->", titles(notes))
        print("  ", notes.sent[-1][2].replace("\n", " / "))
        await mon.check(); print("  and the next check ->", len(notes.sent), "alert(s) in total")
        notes2 = Notes(); mon = LM.LibraryMonitor(notes2)
        await mon.check(); print("  after a restart the same games are not announced again ->", titles(notes2))
        GAMES.extend(game(100 + n, f"Game {n:02d}", -30 - n) for n in range(12))
        await mon.check(); print("  twelve new ->", len(notes2.sent), "alert |", notes2.sent[-1][2].count("•"), "listed |", notes2.sent[-1][2].splitlines()[-1])
        os.environ["GAMEVAULT_NEW_GAMES_ALERT"] = "false"
        GAMES.append(game(200, "Silent Game", -90))
        await mon.check(); print("  alert switched off ->", len(notes2.sent), "alert(s) in total | remembered the game:", "Silent" not in str(notes2.sent))
        os.environ["GAMEVAULT_NEW_GAMES_ALERT"] = "true"
        await mon.check(); print("  switched on again: that game is not announced late ->", len(notes2.sent))
        before = mon.state["newest"]
        os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{CLOSED}"
        GAMES.append(game(201, "While Down", -100))
        await mon.check(); print("  server down -> no alert:", len(notes2.sent), "| state kept:", mon.state["newest"] == before)
        os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{PORT}/"
        await mon.check(); print("  back up -> the game added meanwhile is announced:", notes2.sent[-1][1], "|", notes2.sent[-1][2].replace("\n", " / "))
        from modules.gamevault import tracking as TR
        st = TR.load(); TR.mark_packed(st, "Packed Game (2026)"); TR.save(st)
        before = len(notes2.sent)
        GAMES.append(game(300, "Packed Game", -110))
        await mon.check(); print("  a game the bot packed itself is not announced again:", len(notes2.sent) - before, "alert(s)")
        GAMES.extend([game(301, "Packed Game 2", -120), game(302, "Other Game", -130)])
        await mon.check(); print("  another game is still announced:", notes2.sent[-1][2].replace("\n", " / "))
        os.environ["GAMEVAULT_INTERVAL"] = "5"; print("  GAMEVAULT_INTERVAL=5 ->", LM.LibraryMonitor(Notes()).INTERVAL)
        os.environ["GAMEVAULT_INTERVAL"] = "soon"; print("  GAMEVAULT_INTERVAL=soon ->", LM.LibraryMonitor(Notes()).INTERVAL)
        os.environ.pop("GAMEVAULT_INTERVAL")
        broken = [{"id": 9, "title": "No date"}]
        orig = GS.GameVaultService.recent
        async def undated(self, limit=10): return [GS.game_summary(b) for b in broken]
        GS.GameVaultService.recent = undated
        notes3 = Notes(); await LM.LibraryMonitor(notes3).check(); print("  games without a creation time -> no alert:", titles(notes3))
        GS.GameVaultService.recent = orig

        print("\n== /gamevault ==")
        cog = GCmd.GameVaultCog(types.SimpleNamespace())
        print("  subcommands:", sorted(c.name for c in GCmd.GameVaultCog.gamevault.commands))
        saved = os.environ.pop("GAMEVAULT_API_KEY")
        i = Interaction(); await cog.status.callback(cog, i); print("  not set up ->", i.log)
        os.environ["GAMEVAULT_API_KEY"] = saved
        GAMES[:] = [g for g in GAMES if g["id"] < 100]
        i = Interaction(); await cog.status.callback(cog, i); print("  status ->", i.log[0], "|", flat(i.log[1][2]), "| private:", i.log[1][3])
        STATE["status"] = "UNHEALTHY"
        i = Interaction(); await cog.status.callback(cog, i); print("  unhealthy ->", flat(i.log[1][2]).split(" || ")[2].split(" | ")[0])
        STATE["status"] = "HEALTHY"
        i = Interaction(); await cog.search.callback(cog, i, "hollow"); print("  search ->", flat(i.log[1][2]))
        i = Interaction(); await cog.search.callback(cog, i, "zzz"); print("  search, no match ->", i.log[1][1])
        i = Interaction(); await cog.recent.callback(cog, i)
        print("  recent ->", flat(i.log[1][2]).split(" / ")[0][:80], "| lines:", flat(i.log[1][2]).count(" / ") + 1)
        asked = len(SEEN)
        i = Interaction(admin=False); await cog.reindex.callback(cog, i); print("  re-index by a member ->", i.log, "| asked the server:", len(SEEN) != asked)
        STATE["pending"] = [game(300, "New By Command", 1)]
        i = Interaction(); await cog.reindex.callback(cog, i); print("  re-index by an administrator ->", i.log[1][1])
        os.environ["GAMEVAULT_API_KEY"] = "guest-key"
        i = Interaction(); await cog.reindex.callback(cog, i); print("  the key's user is no administrator ->", i.log[1][1])
        os.environ["GAMEVAULT_API_KEY"] = "admin-key"
        os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{CLOSED}"
        i = Interaction(); await cog.status.callback(cog, i); print("  server down -> status embed:", flat(i.log[1][2])[:70])
        i = Interaction(); await cog.recent.callback(cog, i); print("  server down -> recent:", i.log[1][1])
        os.environ["GAMEVAULT_URL"] = f"http://127.0.0.1:{PORT}/"
    finally:
        await runner.cleanup()


asyncio.run(main())
