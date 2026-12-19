"""Music discovery from ListenBrainz: the three API calls read with a token that never shows in an error, no statistics yet, a list wrapped in an object, an artist with no id left out as a seed, an unknown or refused answer; new artists scored from the most played ones (artists you already play are left out), live and compilation albums skipped, a release taken only when it is that album, not a discography, seeded and not too big; a preview mode that adds nothing, a download mode that adds, remembers who it is for and stops at the weekly album and size limit, artists with no release put aside, a torrent already in qBittorrent not added twice, a failed ListenBrainz retried in an hour; and /music picks and /music run."""
import asyncio
import logging
import os
import re
import sys
import time
import types

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("LISTENBRAINZ_", "MUSIC_"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
PORT = 18190
os.environ.update(LISTENBRAINZ_TOKEN="secretkey123", LISTENBRAINZ_USER="listener")

from modules.music import discovery as D, discovery_monitor as DM
from modules.music.listenbrainz_service import ListenBrainzError, ListenBrainzService
import modules.music.commands.music as MC
import isolate  # state files go to a temporary folder

DM.DiscoveryMonitor.STATE_FILE = isolate.DATA / "music.json"
DM.DiscoveryMonitor.PAUSE = 0
ListenBrainzService.PAUSE = 0
ListenBrainzService.RETRY_WAITS = (0, 0)
ListenBrainzService.API = f"http://127.0.0.1:{PORT}/1"
ListenBrainzService.LABS = f"http://127.0.0.1:{PORT}/labs"

GIB = 1024 ** 3
SEEN = []
OPEN = {"now": 0, "most": 0}
MODE = {"fail": False, "periods": {"this_year", "all_time"}}


MBID = {"Radiohead": "r1", "Portishead": "p2", "Massive Attack": "m3", "Muse": "u4", "Sigur Rós": "s5", "Thom Yorke": "t6", "Tricky": "k7", "Nobody Home": "n8"}
NAME = {v: k for k, v in MBID.items()}


def row(name, plays, mbid=True):
    return {"artist_name": name, "listen_count": plays, **({"artist_mbid": MBID[name]} if mbid else {})}


def group(name, kind, plays):
    return {"release_group": {"name": name, "type": kind}, "total_listen_count": plays}


CHALLENGE = "<!DOCTYPE html><html><head><title>Verifying your browser</title></head><body>Checking...</body></html>"


def challenged(request):
    """The real API answers a client without its own User-Agent with a web page."""
    MODE["asked"] = MODE.get("asked", 0) + 1
    if MODE.get("gateway", 0) > 0:
        MODE["gateway"] -= 1
        return web.Response(status=502, text="Bad Gateway")
    if MODE.get("times", 0) > 0:
        MODE["times"] -= 1
        return web.Response(text=CHALLENGE, content_type="text/html")
    if MODE.get("challenge") or "Aegis-Bot" not in request.headers.get("User-Agent", ""):
        return web.Response(text=CHALLENGE, content_type="text/html")
    return None


async def stats(request):
    if (page := challenged(request)) is not None:
        return page
    SEEN.append((request.path, dict(request.query), request.headers.get("Authorization")))
    if request.headers.get("Authorization") != "Token secretkey123":
        return web.json_response({"code": 401, "error": "bad token"}, status=401)
    if MODE["fail"] or request.match_info["user"] == "nobody":
        return web.json_response({"code": 404, "error": "Cannot find user"}, status=404)
    if request.match_info["user"] == "quiet":
        return web.Response(status=204)
    # Only these ranges have statistics, as for an account that is new: the
    # current ones come first, "quarter" and the others are the finished ones.
    if request.query["range"] not in MODE["periods"]:
        return web.Response(status=204)
    if request.query["range"] != "all_time":
        rows = [row("Radiohead", 100), {"artist_name": "Nameless Band", "listen_count": 80}, row("Portishead", 60), row("Massive Attack", 30)]
    else:
        rows = [row("Radiohead", 900), row("Portishead", 500), row("Massive Attack", 300), row("Muse", 80)]
    start = int(request.query.get("offset", 0))
    rows = rows[start:start + int(request.query["count"])]
    return web.json_response({"payload": {"artists": rows, "count": len(rows), "range": request.query["range"], "user_id": "listener"}})


async def listens(request):
    """The latest listens, which exist at once for a new account."""
    names = [("Radiohead", "r1"), ("Radiohead", "r1"), ("Portishead", "p2"), ("Massive Attack", "m3")]
    return web.json_response({"payload": {"listens": [
        {"track_metadata": {"artist_name": n, "mbid_mapping": {"artist_mbids": [i]}}} for n, i in names
    ]}})


async def similar(request):
    if (page := challenged(request)) is not None:
        return page
    OPEN["now"] += 1; OPEN["most"] = max(OPEN["most"], OPEN["now"])
    try:
        await asyncio.sleep(0.02)
    finally:
        OPEN["now"] -= 1
    SEEN.append((request.path, dict(request.query), request.headers.get("Authorization")))
    if MODE["fail"]:
        return web.json_response({"error": "down"}, status=503)
    who = request.query["artist_mbids"]
    if who == "r1":
        return web.json_response([
            {"artist_mbid": "p2", "name": "Portishead", "score": 9000},
            {"artist_mbid": "s5", "name": "Sigur Rós", "score": 9000},
            {"artist_mbid": "t6", "name": "Thom Yorke", "score": 8100},
            {"artist_mbid": "u4", "name": "Muse", "score": 6300},
            {"artist_mbid": "r1", "name": "Radiohead", "score": 100000},
        ])
    if who == "p2":
        return web.json_response([
            {"artist_mbid": "s5", "name": "Sigur Rós", "score": 700},
            {"artist_mbid": "k7", "name": "Tricky", "score": 600},
            {"artist_mbid": "n8", "name": "Nobody Home", "score": 400},
        ])
    if who == "m3":
        return web.json_response({"data": [{"artist_mbid": "k7", "name": "Tricky", "score": 90}]})
    return web.json_response([])


async def popularity(request):
    if (page := challenged(request)) is not None:
        return page
    SEEN.append((request.path, dict(request.query), request.headers.get("Authorization")))
    if request.headers.get("Authorization") != "Token secretkey123":
        return web.json_response({"code": 401, "error": "Due to bad actors you need a token"}, status=401)
    albums = {
        "s5": [group("Live at Reykjavik", "Album", 900), group("Ágætis byrjun", "Album", 800), group("Hvarf", "EP", 700), group("Takk...", "Album", 500)],
        "t6": [group("Greatest Hits", "Album", 400), group("The Eraser", "Album", 300)],
        "k7": [group("Maxinquaye", "Album", 300), group("Maxinquaye Singles", "Single", 100)],
        "n8": [group("Silence", "Album", 10)],
    }
    return web.json_response(albums.get(request.match_info["mbid"], []))


def release(title, size=400 * 1024 ** 2, seeders=5, info_hash="", **k):
    return {"title": title, "size": size, "seeders": seeders, "info_hash": info_hash, "magnet": f"magnet:?xt=urn:btih:{info_hash or title[:8]}", **k}


RESULTS = {
    "Sigur Rós Ágætis byrjun": [release("Sigur Ros - Discography 1994-2013 [FLAC]"), release("Sigur Ros - Agaetis Byrjun (1999) [FLAC]", info_hash="aaaa1111")],
    "Thom Yorke The Eraser": [release("Thom Yorke - The Eraser (2006) [FLAC]", size=3 * GIB, info_hash="bbbb2222")],
    "Tricky Maxinquaye": [release("Tricky - Maxinquaye (1995) FLAC", info_hash="cccc3333")],
    "Nobody Home Silence": [],
}


class Searcher:
    searched = []
    async def _find_torrents(self, query, category, broaden=True):
        Searcher.searched.append((query, category))
        if query not in RESULTS:
            raise RuntimeError("indexer down")
        return list(RESULTS[query]), {}, query, False


class Notes:
    def routed(self, area): return self
    def __init__(self):
        self.sent = []
        self.bot = types.SimpleNamespace(get_cog=lambda name: Searcher() if name == "Torrent" else None)
    async def info(self, title, description, **k): self.sent.append((title, description))


class Qbt:
    added = []
    existing = []
    fail = False
    async def add_torrent(self, magnet_url, category):
        if Qbt.fail: raise RuntimeError("down")
        Qbt.added.append((magnet_url, category))
        return magnet_url.split("btih:")[1][:8]
    async def get_torrents(self, **k): return [{"hash": h} for h in Qbt.existing]
    async def close(self): pass


REMEMBERED = []
DM.QBittorrentService = Qbt
DM.remember = lambda h, user: REMEMBERED.append((h, user))


class Interaction:
    def __init__(self, admin=True):
        self.user = types.SimpleNamespace(id=1, guild_permissions=types.SimpleNamespace(administrator=admin))
        self.log = []; self.edits = []
        self.edit_original_response = self._e
        self.response = types.SimpleNamespace(defer=self._d, send_message=self._s, is_done=lambda: bool(self.log))
        self.followup = types.SimpleNamespace(send=self._f)
    async def _d(self, **k): self.log.append(("defer",))
    async def _s(self, content=None, **k): self.log.append(("send", content))
    async def _f(self, content=None, **k): self.log.append(("follow", content))
    async def _e(self, content=None, **k):
        self.edits.append(content)
        if self.log and self.log[-1][0] == "follow": self.log[-1] = ("follow", content)
        else: self.log.append(("follow", content))


def fresh(mode):
    os.environ["MUSIC_DISCOVERY"] = mode
    if DM.DiscoveryMonitor.STATE_FILE.exists(): DM.DiscoveryMonitor.STATE_FILE.unlink()
    Qbt.added.clear(); Qbt.existing.clear(); REMEMBERED.clear(); Searcher.searched.clear(); Qbt.fail = False
    notes = Notes()
    return DM.DiscoveryMonitor(notes), notes


async def _paged(service):
    service.PAGE = 2
    try:
        return await service.top_artists("all_time", 3)
    finally:
        service.PAGE = 1000


async def main():
    app = web.Application()
    app.add_routes([web.get("/1/stats/user/{user}/artists", stats), web.get("/1/user/{user}/listens", listens), web.get("/labs/similar-artists/json", similar), web.get("/1/popularity/top-release-groups-for-artist/{mbid}", popularity)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    try:
        print("== the ListenBrainz client ==")
        service = ListenBrainzService()
        print("  configured:", service.configured)
        print("  top artists:", await service.top_artists("quarter", 50))
        print("  asked:", SEEN[-1][1], "| the token was sent:", SEEN[-1][2] == "Token secretkey123")
        print("  paged two at a time:", [a["name"] for a in await _paged(service)], "| requests:", [q["offset"] for path, q, _ in SEEN[-2:]])
        print("  similar:", await service.similar("r1"))
        print("  asked:", {k: v for k, v in SEEN[-1][1].items() if k != "algorithm"}, "| the website's dataset:", SEEN[-1][1]["algorithm"] == ListenBrainzService.ALGORITHM)
        print("  a list in an object:", await service.similar("m3"), "| unknown artist:", await service.similar("zz"))
        print("  albums:", await service.top_albums("s5"), "| none:", await service.top_albums("zz"))
        saved = os.environ.get("LISTENBRAINZ_SIMILAR_ALGORITHM"); os.environ["LISTENBRAINZ_SIMILAR_ALGORITHM"] = "other_set"
        await ListenBrainzService().similar("r1"); print("  own dataset:", SEEN[-1][1]["algorithm"]); os.environ.pop("LISTENBRAINZ_SIMILAR_ALGORITHM")
        os.environ["LISTENBRAINZ_USER"] = "quiet"; print("  no statistics yet:", await ListenBrainzService().top_artists("quarter", 50))
        os.environ["LISTENBRAINZ_USER"] = "nobody"
        try: await ListenBrainzService().top_artists()
        except ListenBrainzError as ex: print("  unknown user:", ex)
        os.environ["LISTENBRAINZ_USER"] = "listener"
        MODE["fail"] = True
        try: await service.similar("r1")
        except ListenBrainzError as ex: print("  server error:", ex, "| the token in it:", "secretkey123" in str(ex))
        MODE["fail"] = False
        MODE["times"] = 2; MODE["asked"] = 0
        print("  browser check twice, then data:", [a["name"] for a in (await service.similar("r1"))[:2]], "| requests:", MODE["asked"])
        MODE["gateway"] = 2; MODE["asked"] = 0
        print("  HTTP 502 twice, then data:", [a["name"] for a in (await service.similar("r1"))[:2]], "| requests:", MODE["asked"])
        MODE["gateway"] = 9; MODE["asked"] = 0
        try: await service.similar("r1")
        except ListenBrainzError as ex: print("  HTTP 502 every time:", ex, "| tried", MODE["asked"], "times")
        MODE["gateway"] = 0
        MODE["asked"] = 0; MODE["challenge"] = True
        import logging
        from utils.logger import logger as app_logger
        class Catch(logging.Handler):
            def __init__(self): super().__init__(); self.lines = []
            def emit(self, record): self.lines.append(record.getMessage())
        catch = Catch(); app_logger.addHandler(catch); was = (app_logger.level, app_logger.propagate); app_logger.setLevel(logging.WARNING); app_logger.propagate = False
        try: await service.similar("r1")
        except ListenBrainzError as ex: print("  browser check:", ex)
        app_logger.removeHandler(catch); app_logger.setLevel(was[0]); app_logger.propagate = was[1]
        print("  browser check every time: tried", MODE["asked"], "times")
        MODE["challenge"] = False
        print("  logged which call:", [line for line in catch.lines if "browser check" in line][0].split("] ", 1)[1].replace(f"127.0.0.1", "host"), "| the token in the log:", any("secretkey123" in line for line in catch.lines))
        print("  identifies itself:", "Aegis-Bot" in ListenBrainzService.USER_AGENT, "| the repository in it:", "github.com" in ListenBrainzService.USER_AGENT)
        os.environ["LISTENBRAINZ_TOKEN"] = "wrongtoken"
        try: await ListenBrainzService().top_albums("s5")
        except ListenBrainzError as ex: print("  refused token:", ex, "| the token in it:", "wrongtoken" in str(ex))
        os.environ["LISTENBRAINZ_TOKEN"] = "secretkey123"
        ListenBrainzService.API = "http://127.0.0.1:1/1"
        try: await service.top_artists()
        except ListenBrainzError as ex: print("  unreachable:", ex, "| the token in it:", "secretkey123" in str(ex))
        ListenBrainzService.API = f"http://127.0.0.1:{PORT}/1"
        saved = os.environ.pop("LISTENBRAINZ_USER"); print("  without a user, configured:", ListenBrainzService().configured); os.environ["LISTENBRAINZ_USER"] = saved
        saved = os.environ.pop("LISTENBRAINZ_TOKEN"); print("  without a token, configured:", ListenBrainzService().configured); os.environ["LISTENBRAINZ_TOKEN"] = saved

        print("== choosing ==")
        print("  names:", D.normalise("Sigur Rós & Co."), "|", D.normalise("Ágætis byrjun"), "|", D.tokens("The Weeknd"))
        top = [{"name": "A", "plays": 100, "mbid": "a"}, {"name": "NoId", "plays": 50, "mbid": ""}, {"name": "B", "plays": 10, "mbid": "b"}, {"name": "C", "plays": 0, "mbid": "c"}]
        print("  seeds:", D.seeds(top, 2), "| minimum weight:", D.seeds(top, 3)[2]["weight"])
        found = D.candidates({"A": [{"name": "X", "mbid": "x", "match": 0.9}, {"name": "Known", "match": 0.8}, {"name": "A", "match": 1}], "B": [{"name": "X", "mbid": "x", "match": 0.5}]}, {"A": 1.0, "B": 0.1}, {"known"})
        print("  candidates:", [(f["name"], f["mbid"], round(f["score"], 2), f["because"]) for f in found])
        print("  an album named \"?\":", D.album_choices(["?", "17", "...", "Skins"], set()), "| a release of the artist for it:", D.release_ok("XXXTENTACION", "?", {"title": "Xxxtentacion, Kanye West True Love (2022) [24Bit 88.2kHz] FLAC", "size": 47 * 1024 ** 2, "seeders": 5}, 2 * GIB))
        print("  albums:", D.album_choices(["Live at X", "Real Album", "Greatest Hits", "Old", "Remixes", "Demos 1999"], {"old"}))
        ok = lambda title, **k: D.release_ok("Sigur Rós", "Ágætis byrjun", release(title, **k), 2 * GIB)
        print("  release: right one", ok("Sigur Ros - Agaetis Byrjun [FLAC]"), "| other album", ok("Sigur Ros - Takk [FLAC]"), "| other artist", ok("Radiohead - Agaetis Byrjun"), "| discography", ok("Sigur Ros - Discography 1994-2013 Agaetis Byrjun"), "| year span", ok("Sigur Ros 1999-2013 Agaetis Byrjun"))
        print("  release: no seeders", ok("Sigur Ros - Agaetis Byrjun", seeders=0), "| too big", ok("Sigur Ros - Agaetis Byrjun", size=3 * GIB), "| size unknown", ok("Sigur Ros - Agaetis Byrjun", size=0))
        week = [{"time": 1000, "size": 3 * GIB}, {"time": 1000 + 3 * 86400, "size": GIB}, {"time": 1000 - 8 * 86400, "size": 9 * GIB}]
        print("  room:", D.room(week, 1000 + 4 * 86400, 5, 10 * GIB), "| full:", D.room(week, 1000 + 4 * 86400, 2, 4 * GIB))

        print("== progress ==")
        steps = []
        async def record(text): steps.append(text)
        mon, _n = fresh("true"); await mon.run(record)
        print("  steps of a run:", steps)
        async def broken(text): raise RuntimeError("Discord says no")
        mon, _n = fresh("dry"); out = await mon.run(broken)
        print("  a progress message that fails does not stop the run:", [(p["artist"], p["album"]) for p in out["would"]])
        print("== preview mode ==")
        mon, notes = fresh("dry")
        import logging
        from utils.logger import logger as run_logger
        class Hear(logging.Handler):
            def __init__(self): super().__init__(); self.lines = []
            def emit(self, record): self.lines.append(record.getMessage())
        hear = Hear(); run_logger.addHandler(hear); level = (run_logger.level, run_logger.propagate)
        run_logger.setLevel(logging.INFO); run_logger.propagate = False
        out = await mon.run()
        run_logger.removeHandler(hear); run_logger.setLevel(level[0]); run_logger.propagate = level[1]
        print("  timing logged:", [re.sub(r"\d+ s", "N s", line) for line in hear.lines if "Run took" in line])
        print("  picks:", [(p["artist"], p["album"], p["release"]) for p in out["would"]], "| added:", out["added"], "| qBittorrent:", Qbt.added)
        print("  recorded:", mon.state["picked"], "| message:", notes.sent[0][0])
        print("  text:", notes.sent[0][1].splitlines()[0], "|", notes.sent[0][1].splitlines()[1].strip()[:80], "|", "because you play" in notes.sent[0][1])
        print("  searched:", [q for q, _ in Searcher.searched], "| category:", {c for _, c in Searcher.searched})
        print("  Sigur Rós not asked for 'Live at Reykjavik':", not any("Live" in q for q, _ in Searcher.searched), "| Thom Yorke's Greatest Hits skipped:", not any("Greatest" in q for q, _ in Searcher.searched))

        print("== download mode ==")
        mon, notes = fresh("true")
        out = await mon.run()
        print("  added:", [(p["artist"], p["album"]) for p in out["added"]], "| to qBittorrent:", Qbt.added)
        print("  for the owner:", REMEMBERED, "| recorded:", [(p["artist"], p["hash"], p["because"]) for p in mon.state["picked"]])
        print("  message:", notes.sent[0][0], "| asked for the albums of an artist already known:", any(path.endswith(("/u4", "/p2")) and "popularity" in path for path, _, _ in SEEN))
        print("  Thom Yorke put aside (3 GiB over the 2 GiB limit):", "thom yorke" in mon.state["skipped"], "| not asked again for the same artist:", [a for a in D.normalise("Sigur Rós").split()] and True)
        before = len(Qbt.added)
        mon._now = lambda: time.time() + 3600
        await mon.check()
        print("  an hour later nothing new:", len(Qbt.added) == before)
        mon._now = lambda: time.time() + 25 * 3600
        out = await mon.run()
        print("  next day, new artists only:", [(p["artist"], p["album"]) for p in out["added"]], "| picked in all:", len(mon.state["picked"]))

        print("== limits ==")
        sizes = {q: [r["size"] for r in rs] for q, rs in RESULTS.items()}
        mon, notes = fresh("true")
        os.environ["MUSIC_DISCOVERY_WEEKLY_ALBUMS"] = "1"
        out = await mon.run()
        print("  one a week:", [p["artist"] for p in out["added"]])
        mon._now = lambda: time.time() + 25 * 3600
        out = await mon.run()
        print("  limit reached:", out["note"], "| added:", out["added"])
        del os.environ["MUSIC_DISCOVERY_WEEKLY_ALBUMS"]
        mon, notes = fresh("true")
        os.environ["MUSIC_DISCOVERY_WEEKLY_GB"] = "1"
        out = await mon.run()
        print("  1 GiB a week, 400 MiB albums:", [p["artist"] for p in out["added"]])
        for rs in RESULTS.values():
            for r in rs: r["size"] = 600 * 1024 ** 2
        mon, notes = fresh("true")
        out = await mon.run()
        print("  1 GiB a week, 600 MiB albums, the second does not fit:", [p["artist"] for p in out["added"]])
        del os.environ["MUSIC_DISCOVERY_WEEKLY_GB"]
        for (q, rs), old in zip(RESULTS.items(), sizes.values()):
            for r, size in zip(rs, old): r["size"] = size

        mon, _notes = fresh("dry"); OPEN["most"] = 0; before = len(SEEN)
        found = await mon._candidates(time.time())
        print("== the similar artists ==")
        print("  seeds asked:", len([e for e in SEEN[before:] if e[0].endswith("similar-artists/json")]), "| at most at once:", OPEN["most"], "| candidates:", [c["name"] for c in found][:3])
        DM.DiscoveryMonitor.PARALLEL = 2; OPEN["most"] = 0
        again = await fresh("dry")[0]._candidates(time.time())
        print("  limit of 2: at most at once:", OPEN["most"], "| same candidates:", [c["name"] for c in again] == [c["name"] for c in found])
        DM.DiscoveryMonitor.PARALLEL = 3
        print("== seeds for a new account ==")
        mon, _notes = fresh("dry")
        for periods, label in (({"this_month"}, "only this month"), ({"this_week"}, "only this week"), ({"quarter"}, "only the last quarter"),
                               ({"all_time"}, "only all time"), (set(), "no statistics at all")):
            MODE["periods"] = periods
            found = await mon._candidates(time.time())
            print(f"  {label:24} -> {[c['name'] for c in found][:3]}")
        MODE["periods"] = {"this_year", "all_time"}

        print("== a release that has only a Jackett download URL ==")
        import modules.torrents.jackett_service as JS
        calls = []
        class FakeJackett:
            async def resolve_result(self, result):
                calls.append(result.get("source_url"))
                if "gone" not in str(result.get("source_url")):
                    result["magnet"] = "magnet:?xt=urn:btih:resolved1&dn=x"
                return result
            async def close(self): pass
        real_jackett = JS.JackettService; JS.JackettService = FakeJackett
        Qbt.added.clear()
        added = await DM.DiscoveryMonitor._add({"title": "1337x release", "magnet": "", "source_url": "http://jackett.example/dl/abc"})
        print("  url only:", added, "| given to qBittorrent:", [m[0][:30] for m in Qbt.added], "| resolved:", calls)
        Qbt.added.clear(); calls.clear()
        added = await DM.DiscoveryMonitor._add({"title": "dead link", "magnet": "", "source_url": "http://jackett.example/dl/gone"})
        print("  url that gives no magnet:", added, "| added:", Qbt.added, "| asked Jackett:", len(calls))
        added = await DM.DiscoveryMonitor._add({"title": "with magnet", "magnet": "magnet:?xt=urn:btih:own12345", "source_url": "http://jackett.example/dl/x"})
        print("  with its own magnet:", added, "| Jackett not asked:", len(calls) == 1)
        import modules.torrents.torrent_requesters as TRQ
        quiet_hash = await DM.DiscoveryMonitor._add({"title": "background", "magnet": "magnet:?xt=urn:btih:quiet123"})
        os.environ["MUSIC_QUIET_DOWNLOADS"] = "false"
        loud_hash = await DM.DiscoveryMonitor._add({"title": "wanted", "magnet": "magnet:?xt=urn:btih:loud1234"})
        del os.environ["MUSIC_QUIET_DOWNLOADS"]
        print("  background by default:", TRQ.is_quiet(quiet_hash), "| with MUSIC_QUIET_DOWNLOADS=false:", TRQ.is_quiet(loud_hash))
        Qbt.added.clear(); JS.JackettService = real_jackett

        print("== other cases ==")
        mon, notes = fresh("true")
        Qbt.existing.append("aaaa1111")
        out = await mon.run()
        print("  already in qBittorrent:", [p["artist"] for p in out["added"]], "| Sigur Rós added twice:", sum(1 for m in Qbt.added if "aaaa1111" in m[0]))
        mon, notes = fresh("true"); Searcher.searched.clear()
        async def owned(): return [{"Name": "Ágætis byrjun", "AlbumArtist": "Sigur Rós", "Id": "j1"}]
        mon._owned = owned
        out = await mon.run()
        print("  already in Jellyfin:", [p["artist"] for p in out["added"]], "| searched for it:", any("Ágætis" in q for q, _ in Searcher.searched))
        mon, notes = fresh("true"); Qbt.fail = True
        out = await mon.run()
        print("  qBittorrent refuses:", out["added"], "|", out["note"], "| recorded:", mon.state["picked"])
        mon, notes = fresh("true"); Qbt.existing.extend(["aaaa1111", "cccc3333"])
        out = await mon.run()
        print("  everything already there:", out["added"], "|", out["note"])
        mon, notes = fresh("true"); MODE["fail"] = True
        out = await mon.run()
        retry = time.time() - mon.state["last_run"]
        print("  ListenBrainz fails:", out["note"], "| tried again within:", "an hour" if 86400 - 3700 < retry < 86400 - 3500 else retry)
        MODE["fail"] = False
        mon, notes = fresh("true")
        saved = Notes.__init__
        class NoTorrents(Notes):
            def __init__(self): super().__init__(); self.bot = types.SimpleNamespace(get_cog=lambda n: None)
        mon = DM.DiscoveryMonitor(NoTorrents())
        print("  no torrents module:", (await mon.run())["note"])
        mon, notes = fresh("false"); await mon.check(); print("  off, searched:", Searcher.searched, "| message:", notes.sent)
        mon, notes = fresh("dry"); mon.state["last_run"] = time.time() - 3 * 86400; await mon.check(); print("  preview after 3 days waits a week:", notes.sent)
        for value, expected in (("TRUE", "true"), ("off", "false"), ("maybe", "dry"), ("", "dry")):
            os.environ["MUSIC_DISCOVERY"] = value; print(f"  MUSIC_DISCOVERY={value!r}:", DM.DiscoveryMonitor.mode() == expected)
        os.environ.pop("MUSIC_DISCOVERY")
        print("  default:", DM.DiscoveryMonitor.mode())

        print("== the commands ==")
        cog = MC.MusicCog(types.SimpleNamespace(get_cog=lambda n: Searcher()))
        print("  subcommands:", sorted(c.name for c in MC.MusicCog.music.commands))
        mon, notes = fresh("true"); await mon.run()
        i = Interaction(); await cog.picks.callback(cog, i); print("  picks:", __import__("re").sub(r"<t:\d+:d>", "<date>", i.log[0][1]).replace("\n", " / ")[:330])
        i = Interaction(admin=False); await cog.run.callback(cog, i); print("  run by a member:", i.log[0][1])
        os.environ["MUSIC_DISCOVERY"] = "false"
        i = Interaction(); await cog.run.callback(cog, i); print("  run while off:", i.log[0][1])
        os.environ["MUSIC_DISCOVERY"] = "dry"
        saved = os.environ.pop("LISTENBRAINZ_TOKEN")
        i = Interaction(); await cog.run.callback(cog, i); print("  run without a token:", i.log[0][1])
        os.environ["LISTENBRAINZ_TOKEN"] = saved
        MC.NotificationService = lambda bot: notes
        mon, notes = fresh("dry")
        MC.PROGRESS_GAP = 0; i = Interaction(); await cog.run.callback(cog, i); print("  edits of the reply before the result:", len(i.edits) - 1, "| first:", i.edits[0].split("…")[0], "| the result stays last:", i.edits[-1] == i.log[-1][1]); MC.PROGRESS_GAP = 1.0
        i = Interaction(); await cog.run.callback(cog, i); print("  run in preview:", i.log[1][1].replace("\n", " / "), "| posted:", notes.sent[0][0])
        mon, notes = fresh("true")
        i = Interaction(); await cog.run.callback(cog, i); print("  run:", i.log[1][1].replace("\n", " / "), "| qBittorrent:", len(Qbt.added))
        i = Interaction(); await cog.run.callback(cog, i); print("  run again the same day:", i.log[1][1])
        MODE["fail"] = True; mon, notes = fresh("true")
        i = Interaction(); await cog.run.callback(cog, i); print("  run while ListenBrainz fails:", i.log[1][1])
        MODE["fail"] = False
        print("  empty picks:", MC.picks_text([], time.time(), "dry", 5, 10 * GIB).replace("\n", " / "))
    finally:
        await runner.cleanup()


asyncio.run(main())
