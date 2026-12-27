"""Daily mixes in Jellyfin from ListenBrainz listening: reading the latest listens, matching artists by id or name, one track per artist in turn, creating each playlist once and refilling it after, finding a playlist whose id was lost, a deleted playlist, too few tracks, every way the setup can be incomplete, the nightly schedule and the /music mixes command."""
import asyncio
import json
import logging
import os
import random
import sys
import time
import types
from datetime import datetime, timezone

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("LISTENBRAINZ_", "MUSIC_", "JELLYFIN_"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
PORT = 18191
os.environ.update(
    LISTENBRAINZ_TOKEN="secretkey123", LISTENBRAINZ_USER="listener",
    JELLYFIN_1_URL=f"http://127.0.0.1:{PORT}/jf", JELLYFIN_1_API_KEY="jk", JELLYFIN_1_NAME="Home", JELLYFIN_1_USER="Guylian",
    MUSIC_PLAYLISTS="true", MUSIC_PLAYLISTS_SIZE="10", MUSIC_PLAYLISTS_DAILY_JAMS="false",  # Daily Jams: check_music_daily_jams.py
)

from modules.jellyfin.jellyfin_service import JellyfinService
from modules.music import discovery_monitor as DM, playlist_monitor as PM, playlists as P
from modules.music.listenbrainz_service import ListenBrainzService
import modules.music.commands.music as MC
import isolate  # state files go to a temporary folder

PM.PlaylistMonitor.STATE_FILE = isolate.DATA / "playlists.json"
DM.DiscoveryMonitor.STATE_FILE = isolate.DATA / "music.json"
DM.DiscoveryMonitor.PAUSE = 0
ListenBrainzService.PAUSE = 0
ListenBrainzService.API = f"http://127.0.0.1:{PORT}/1"
ListenBrainzService.LABS = f"http://127.0.0.1:{PORT}/labs"

MODE = {"nostats": False, "few": False, "lb_fail": False, "create_fail": False, "owned": False}
PLAYLISTS = {}     # id -> {"name", "owner", "entries": [(entry id, item id)]}
LOG = []
COUNTER = [0]
PLAYED = []        # tracks with Jellyfin's own play counts; none unless a section adds them


def played(artist, count, days_ago, title="x"):
    when = datetime.fromtimestamp(time.time() - days_ago * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.1234567Z")
    return {"Id": f"{artist}-{title}", "Name": title, "Artists": [artist, "A Guest"], "UserData": {"PlayCount": count, "LastPlayedDate": when, "Played": True}}



def listen(artist, mbid=None):
    meta = {"artist_name": artist, "track_name": "x"}
    if mbid: meta["mbid_mapping"] = {"artist_mbids": [mbid]}
    return {"track_metadata": meta}


LISTENS = [listen("Solar Fields", "sf")] * 5 + [listen("Tycho", "ty")] * 3 + [listen("Nobody Owns", "no")] * 4 + [listen("Boards of Canada", "boc")] * 2 + [listen("No Id Band")]
ARTISTS = [
    {"Name": "Solar Fields", "Id": "A1", "ProviderIds": {"MusicBrainzArtist": "sf"}},
    {"Name": "Tycho", "Id": "A2", "ProviderIds": {"MusicBrainzArtist": "ty"}},
    {"Name": "Carbon Based Lifeforms", "Id": "A3", "ProviderIds": {}},
    {"Name": "Aphex Twin", "Id": "A4"},
    {"Name": "Hammock", "Id": "A5", "ProviderIds": {"MusicBrainzArtist": "ham"}},
    {"Name": "Boards Of Canada", "Id": "A6", "ProviderIds": {"MusicBrainzArtist": "boc"}},
]
SIMILAR = {
    "sf": [{"name": "Carbon Based Lifeforms", "artist_mbid": "cbl", "score": 100}, {"name": "Tycho", "artist_mbid": "ty", "score": 80}, {"name": "Hammock", "artist_mbid": "ham", "score": 50}],
    "ty": [{"name": "Hammock", "artist_mbid": "ham", "score": 90}, {"name": "Solar Fields", "artist_mbid": "sf", "score": 60}],
    "boc": [{"name": "Unowned Band", "artist_mbid": "ub", "score": 70}],
    "no": [],
}
ALL_TIME = [{"artist_name": "Solar Fields", "artist_mbid": "sf", "listen_count": 90}, {"artist_name": "Carbon Based Lifeforms", "artist_mbid": "cbl", "listen_count": 60}, {"artist_name": "Aphex Twin", "listen_count": 40}, {"artist_name": "Tycho", "artist_mbid": "ty", "listen_count": 30}]


def challenged(request):
    """The real API answers a client without its own User-Agent with a web page."""
    if "Aegis-Bot" not in request.headers.get("User-Agent", ""):
        return web.Response(text="<html><title>Verifying your browser</title></html>", content_type="text/html")
    return None


async def listens(request):
    if (page := challenged(request)) is not None:
        return page
    LOG.append(("listens", request.match_info["user"], request.query.get("count"), request.headers.get("Authorization")))
    if MODE["lb_fail"]: return web.Response(status=500)
    items = LISTENS if request.match_info["user"] == "listener" else []
    return web.json_response({"payload": {"listens": items}})


async def stats(request):
    if MODE["nostats"]:
        return web.Response(status=204)
    return web.json_response({"payload": {"artists": ALL_TIME}})


async def similar(request):
    return web.json_response(SIMILAR.get(request.query["artist_mbids"], []))


async def popularity(request):
    albums = {"no": "Silence", "ub": "Echoes", "boc": "Geogaddi"}
    name = albums.get(request.match_info["mbid"])
    return web.json_response([{"release_group": {"name": name, "type": "Album"}, "total_listen_count": 50}] if name else [])


def release(title, info_hash):
    return {"title": title, "size": 400 * 1024 ** 2, "seeders": 5, "info_hash": info_hash, "magnet": f"magnet:?xt=urn:btih:{info_hash}"}


RESULTS = {"Nobody Owns Silence": [release("Nobody Owns - Silence (2020) [FLAC]", "aaaa1111")], "Unowned Band Echoes": [release("Unowned Band - Echoes (2018) FLAC", "bbbb2222")]}


class Searcher:
    searched = []
    async def _find_torrents(self, query, category, broaden=True):
        Searcher.searched.append(query)
        return list(RESULTS.get(query, [])), {}, query, False


class Notes:
    def __init__(self, torrents=True):
        self.sent = []
        self.bot = types.SimpleNamespace(get_cog=lambda name: Searcher() if name == "Torrent" and torrents else None)
    async def info(self, title, description, **k): self.sent.append((title, description))


class Qbt:
    added = []
    fail = False
    async def add_torrent(self, magnet_url, category):
        if Qbt.fail: return None
        Qbt.added.append((magnet_url, category))
        return magnet_url.split("btih:")[1][:8]
    async def get_torrents(self, **k): return []
    async def close(self): pass


DM.QBittorrentService = Qbt
DM.remember = lambda h, user: None


async def users(request):
    return web.json_response([{"Name": "Guylian", "Id": "u1"}, {"Name": "Other", "Id": "u2"}])


async def artists(request):
    return web.json_response({"Items": ARTISTS})


async def items(request):
    q = request.query
    if q.get("IncludeItemTypes") == "MusicAlbum":
        return web.json_response({"Items": [{"Id": "al1", "Name": "Silence", "AlbumArtist": "Nobody Owns"}] if MODE["owned"] else []})
    if q.get("IncludeItemTypes") == "Playlist":
        return web.json_response({"Items": [{"Id": pid, "Name": p["name"]} for pid, p in PLAYLISTS.items() if p["owner"] == q.get("UserId")]})
    if q.get("Filters") == "IsPlayed":
        LOG.append(("played", q["SortBy"], q["SortOrder"], q["UserId"], q["EnableUserData"]))
        key = (lambda t: t["UserData"]["LastPlayedDate"]) if q["SortBy"] == "DatePlayed" else (lambda t: t["UserData"]["PlayCount"])
        return web.json_response({"Items": sorted(PLAYED, key=key, reverse=True)[:int(q["Limit"])]})
    LOG.append(("tracks", q["ArtistIds"], q["Limit"], q["UserId"]))
    count = 1 if MODE["few"] else MODE.get("owns") or int(q["Limit"])
    return web.json_response({"Items": [{"Id": f"{q['ArtistIds']}-t{n}", "Name": f"Track {n}"} for n in range(1, count + 1)]})


def entry(item):
    COUNTER[0] += 1
    return (f"e{COUNTER[0]}", item)


async def create(request):
    body = await request.json()
    if MODE["create_fail"]: return web.Response(status=500, text="boom")
    LOG.append(("create", body))
    COUNTER[0] += 1
    pid = f"pl{COUNTER[0]}"
    PLAYLISTS[pid] = {"name": body["Name"], "owner": body["UserId"], "entries": [entry(i) for i in body["Ids"]]}
    return web.json_response({"Id": pid})


async def playlist_items(request):
    p = PLAYLISTS.get(request.match_info["id"])
    if p is None or request.query.get("userId") != p["owner"]: return web.Response(status=404, text="Playlist not found")
    return web.json_response({"Items": [{"Id": i, "PlaylistItemId": e} for e, i in p["entries"]]})


async def add_items(request):
    p = PLAYLISTS.get(request.match_info["id"])
    if p is None: return web.Response(status=404)
    # Jellyfin (10.10) ignores a track that is already in the playlist.
    have = {i for _e, i in p["entries"]}
    fresh = [i for i in dict.fromkeys(request.query["ids"].split(",")) if i not in have]
    LOG.append(("add", request.match_info["id"], request.query["userId"], len(fresh)))
    p["entries"] += [entry(i) for i in fresh]
    return web.Response(status=204)


async def remove_items(request):
    p = PLAYLISTS.get(request.match_info["id"])
    if p is None: return web.Response(status=404)
    gone = set(request.query["entryIds"].split(","))
    LOG.append(("remove", len(gone)))
    p["entries"] = [(e, i) for e, i in p["entries"] if e not in gone]
    return web.Response(status=204)


def numbers(playlist):
    return sorted(i for _, i in PLAYLISTS[playlist]["entries"])


async def remove_cover(request):
    LOG.append(("cover removed", request.match_info["id"]))
    return web.Response(status=204)


async def refresh(request):
    LOG.append(("cover", request.match_info["id"], dict(request.query)))
    return web.Response(status=500 if MODE.get("cover_fail") else 204)


async def main():
    app = web.Application()
    app.add_routes([
        web.get("/1/user/{user}/listens", listens), web.get("/1/stats/user/{user}/artists", stats), web.get("/labs/similar-artists/json", similar), web.get("/1/popularity/top-release-groups-for-artist/{mbid}", popularity),
        web.get("/jf/Users", users), web.get("/jf/Artists", artists), web.get("/jf/Items", items), web.post("/jf/Playlists", create),
        web.get("/jf/Playlists/{id}/Items", playlist_items), web.post("/jf/Playlists/{id}/Items", add_items), web.delete("/jf/Playlists/{id}/Items", remove_items),
        web.post("/jf/Items/{id}/Refresh", refresh), web.delete("/jf/Items/{id}/Images/Primary", remove_cover),
    ])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    day = lambda d, h=5: datetime(2026, 12, d, h, 0)
    try:
        print("== the latest listens ==")
        print("  artists:", await ListenBrainzService().recent_artists(200))
        print("  asked:", LOG[-1][2], "| the token was sent:", LOG[-1][3] == "Token secretkey123")
        os.environ["LISTENBRAINZ_USER"] = "quiet"; print("  no listens:", await ListenBrainzService().recent_artists(200)); os.environ["LISTENBRAINZ_USER"] = "listener"

        print("== choosing ==")
        share = lambda *owned: [sum(t["Id"][0] == "abcdefgh"[a] for t in P.interleave([[{"Id": f"{'abcdefgh'[a]}{n}"} for n in range(c)] for a, c in enumerate(owned)], 30)) for a in range(len(owned))]
        print("  a mix of 30, tracks of each artist when they own enough:", share(40, 40, 40, 40, 40), "| three own little, the others fill it:", share(40, 2, 1, 40, 3, 40), "| at most 10 of one:", share(40, 2), share(40))
        library = P.Library(ARTISTS)
        print("  by id, though the name differs:", library.find("Boards of Canada", "boc")["Id"], "| by name, any case or accents:", library.find("hammock")["Id"], library.find("Solar  Fields!")["Id"], "| not there:", library.find("Nobody Owns", "no"))
        print("  the id is trusted over the name:", library.find("Tycho", "sf")["Id"])
        print("  owned, in order, once:", [a["Id"] for a in P.owned([{"name": "Tycho"}, {"name": "Nobody"}, {"name": "Solar Fields", "mbid": "sf"}, {"name": "solar fields"}], library)])
        pools = [[{"Id": f"{a}{n}"} for n in range(5)] for a in "xyz"]
        mix = P.interleave(pools, 7, 3, random.Random(1))
        print("  one in turn:", len(mix), "| at most 3 of an artist:", all(sum(t["Id"][0] == a for t in mix) <= 3 for a in "xyz"), "| no repeats:", len({t["Id"] for t in mix}) == len(mix), "| first round has all three:", {t["Id"][0] for t in mix[:3]} == set("xyz"))
        print("  fewer tracks than asked:", len(P.interleave([[{"Id": "a1"}], [{"Id": "b1"}, {"Id": "b2"}]], 10)), "| a track on two pools once:", len(P.interleave([[{"Id": "s"}], [{"Id": "s"}]], 10)), "| none:", P.interleave([], 5))
        rows = {"A": [{"name": "Hammock", "match": 1.0}, {"name": "A", "match": 0.9}], "B": [{"name": "Hammock", "match": 0.5}, {"name": "Zed", "match": 1.0}]}
        print("  similar, best first, seeds left out:", [(w["name"], round(w["score"], 2)) for w in P.similar_wanted(rows, {"A": 10, "B": 2}, {"a", "b"})])

        print("== the first night ==")
        monitor = PM.PlaylistMonitor(); monitor._now = lambda: day(14)
        out = await monitor.run()
        for key, mix in out["mixes"].items(): print(f"  {key:10} {mix['tracks']} tracks | {mix['note']} | {sorted(mix['artists'])}")
        print("  note:", repr(out["note"]), "| playlists:", sorted(p["name"] for p in PLAYLISTS.values()))
        create_calls = [e[1] for e in LOG if e[0] == "create"]
        print("  create body:", {k: v for k, v in create_calls[0].items() if k != "Ids"}, "| ids sent:", len(create_calls[0]["Ids"]))
        print("  tracks asked of each artist, for the user:", sorted({(e[2], e[3]) for e in LOG if e[0] == "tracks"}))
        favourites = PLAYLISTS[monitor.state["ids"]["favourites"]]
        print("  your artists hold only owned ones:", sorted({i.split("-")[0] for _, i in favourites["entries"]}), "| ids stored:", sorted(monitor.state["ids"]))
        print("  similar:", sorted({i.split("-")[0] for _, i in PLAYLISTS[monitor.state['ids']['similar']]['entries']}), "| rediscover:", sorted({i.split("-")[0] for _, i in PLAYLISTS[monitor.state['ids']['rediscover']]['entries']}))
        print("  day recorded:", monitor.state["day"], "| state file written:", PM.PlaylistMonitor.STATE_FILE.exists())

        print("== the next night ==")
        before = {pid: numbers(pid) for pid in PLAYLISTS}; LOG.clear()
        out = await PM.PlaylistMonitor().run()
        print("  notes:", [m["note"] for m in out["mixes"].values()], "| playlists made in all:", len(PLAYLISTS), "| creates:", sum(e[0] == "create" for e in LOG))
        print("  same ids, old entries removed, no doubles:", all(len(p["entries"]) == len({i for _, i in p["entries"]}) for p in PLAYLISTS.values()), "|", sorted(len(p["entries"]) for p in PLAYLISTS.values()))
        print("  no track of the night before:", {out["mixes"][k]["name"]: not set(before[pid]) & set(numbers(pid)) for k, pid in PM.PlaylistMonitor().state["ids"].items()})
        covers = [e for e in LOG if e[0] == "cover"]
        print("  covers made again, after the tracks:", sorted(e[1] for e in covers) == sorted(PLAYLISTS), "|", covers[0][2], "| last two calls:", [e[0] for e in LOG[-2:]])
        MODE["cover_fail"] = True; out = await PM.PlaylistMonitor().run(); MODE["cover_fail"] = False
        print("  a cover that is not made does not fail the night:", [(m["note"], m.get("failed")) for m in out["mixes"].values()], repr(out["note"]))

        print("== a small library ==")
        MODE["owns"] = 5; first = await PM.PlaylistMonitor().run(); pid = PM.PlaylistMonitor().state["ids"]["favourites"]; old = numbers(pid)
        out = await PM.PlaylistMonitor().run(); now = [i for _e, i in PLAYLISTS[pid]["entries"]]; new = [i for i in now if i not in old]
        print("  15 tracks for a mix of 10:", len(now), "tracks,", len(new), "new:", out["mixes"]["favourites"]["note"], "| the new ones on top:", now[:len(new)] == new)
        MODE["owns"] = 0
        print("  chosen last when they were in it:", [t["Id"] for t in P.fresh_first([{"Id": n} for n in "abcd"], {"a", "c"})])

        print("== a refill that shares tracks with the playlist ==")
        S = JellyfinService()
        made = await S.create_playlist("Home", "u1", "Overlap", ["t1", "t2", "t3"])
        entries = await S.playlist_entries("Home", "u1", made)
        LOG.clear()
        ok = await S.replace_playlist("Home", "u1", made, ["t2", "t3", "t4", "t5"], entries)
        after = await S.playlist_entries("Home", "u1", made)
        print("  ok:", ok, "| now holds, new ones first:", [i for i, _e in after], "| added:", [e[3] for e in LOG if e[0] == "add"], "| removed:", [e[1] for e in LOG if e[0] == "remove"], "| added as the owner:", {e[2] for e in LOG if e[0] == "add"})
        again = await S.replace_playlist("Home", "u1", made, ["t5", "t4", "t2", "t3"], await S.playlist_entries("Home", "u1", made))
        LOG.clear(); unchanged = await S.replace_playlist("Home", "u1", made, ["t5", "t4", "t2", "t3"], await S.playlist_entries("Home", "u1", made))
        print("  nothing new: nothing moved:", unchanged, [e[0] for e in LOG if e[0] in {"add", "remove"}])
        print("  the same tracks in another order:", again, "|", sorted(i for i, _e in await S.playlist_entries("Home", "u1", made)))
        PLAYLISTS[made]["entries"].append(entry("t2"))
        await S.replace_playlist("Home", "u1", made, ["t2", "t3", "t4", "t5"], await S.playlist_entries("Home", "u1", made))
        print("  a track that is in the playlist twice is kept once:", sorted(i for i, _e in await S.playlist_entries("Home", "u1", made)))
        PLAYLISTS.pop(made)

        print("== the id is lost ==")
        monitor = PM.PlaylistMonitor(); monitor.state["ids"] = {}; monitor.save_state(); LOG.clear()
        out = await monitor.run()
        print("  notes:", [m["note"] for m in out["mixes"].values()], "| playlists in all:", len(PLAYLISTS), "| ids stored again:", sorted(monitor.state["ids"]))

        print("== a playlist was deleted in Jellyfin ==")
        del PLAYLISTS[monitor.state["ids"]["similar"]]; LOG.clear()
        out = await monitor.run()
        print("  notes:", {k: m["note"] for k, m in out["mixes"].items()}, "| playlists in all:", len(PLAYLISTS))

        print("== a playlist of someone else with the same name ==")
        PLAYLISTS["other"] = {"name": "Daily Mix - Similar", "owner": "u2", "entries": [("o1", "keep")]}
        monitor.state["ids"].pop("similar"); LOG.clear()
        await monitor.run()
        print("  theirs untouched:", PLAYLISTS["other"]["entries"], "| ours is another:", monitor.state["ids"]["similar"] != "other")
        del PLAYLISTS["other"]

        print("== Jellyfin refuses to create a playlist ==")
        for pid in list(PLAYLISTS): del PLAYLISTS[pid]
        PM.PlaylistMonitor.STATE_FILE.unlink(); failing = PM.PlaylistMonitor(); MODE["create_fail"] = True
        out = await failing.run()
        print("  notes:", {k: (m["note"], m.get("failed")) for k, m in out["mixes"].items()}, "| day recorded:", repr(failing.state["day"]), "| tried again in:", round((failing.state["next"] - time.time()) / 60), "minutes")
        MODE["create_fail"] = False
        out = await failing.run(); print("  once it works:", [m["note"] for m in out["mixes"].values()], "| day recorded:", failing.state["day"] != "", "| next:", failing.state["next"])

        print("== artists the mixes want and the library lacks ==")
        out = await PM.PlaylistMonitor(Notes()).run()
        print("  listed, nothing downloaded while it is off:", {k: m["missing"] for k, m in out["mixes"].items()}, "|", out["downloads"], "| qBittorrent:", Qbt.added)
        text = MC.mixes_text(out)
        print("  in the command text:", [line.strip() for line in text.split("\n") if "not in your library" in line])

        print("== downloading them ==")
        os.environ["MUSIC_PLAYLISTS_DOWNLOAD"] = "true"
        if DM.DiscoveryMonitor.STATE_FILE.exists(): DM.DiscoveryMonitor.STATE_FILE.unlink()
        notes = Notes(); Searcher.searched.clear()
        import logging, re
        from utils.logger import logger as plog
        class Hear(logging.Handler):
            def __init__(self): super().__init__(); self.lines = []
            def emit(self, record): self.lines.append(record.getMessage())
        hear = Hear(); plog.addHandler(hear); level = (plog.level, plog.propagate); plog.setLevel(logging.INFO); plog.propagate = False
        out = await PM.PlaylistMonitor(notes).run()
        print("  downloads:", [(d["artist"], d["album"]) for d in out["downloads"]], "| note:", repr(out["download_note"]))
        print("  logged:", [line for line in hear.lines if "MusicPlaylists" in line])
        print("  searched, without the artist that has no id:", Searcher.searched, "| qBittorrent:", [(m[0][-8:], m[1]) for m in Qbt.added])
        print("  the alert:", notes.sent[0][0], "| because:", [line.split("because you play ")[1] for line in notes.sent[0][1].split("\n") if "because" in line])
        print("  the mixes were written first:", {k: m["note"] for k, m in out["mixes"].items()})
        text = MC.mixes_text(out)
        print("  in the command text:", [line for line in text.split("\n") if line.startswith("Downloading")])
        print("  one record for the weekly limit:", [(p["artist"], p["album"]) for p in json.loads(DM.DiscoveryMonitor.STATE_FILE.read_text())["picked"]])
        hear.lines.clear(); os.environ["MUSIC_PLAYLISTS_DOWNLOAD"] = "false"
        await PM.PlaylistMonitor(Notes()).run()
        print("  logged while off:", [line for line in hear.lines if "MusicPlaylists" in line])
        os.environ["MUSIC_PLAYLISTS_DOWNLOAD"] = "true"; plog.removeHandler(hear); plog.setLevel(level[0]); plog.propagate = level[1]
        Qbt.added.clear(); Searcher.searched.clear()
        os.environ["MUSIC_DISCOVERY_WEEKLY_ALBUMS"] = "2"
        out = await PM.PlaylistMonitor(Notes()).run()
        print("  the weekly limit is shared with the discovery:", out["downloads"], "|", out["download_note"], "| qBittorrent:", Qbt.added)
        del os.environ["MUSIC_DISCOVERY_WEEKLY_ALBUMS"]
        if DM.DiscoveryMonitor.STATE_FILE.exists(): DM.DiscoveryMonitor.STATE_FILE.unlink()
        os.environ["MUSIC_PLAYLISTS_DOWNLOAD_ALBUMS"] = "1"
        out = await PM.PlaylistMonitor(Notes()).run(); print("  one a night:", [(d["artist"], d["album"]) for d in out["downloads"]])
        del os.environ["MUSIC_PLAYLISTS_DOWNLOAD_ALBUMS"]
        if DM.DiscoveryMonitor.STATE_FILE.exists(): DM.DiscoveryMonitor.STATE_FILE.unlink()
        MODE["owned"] = True; Qbt.added.clear(); Searcher.searched.clear()
        out = await PM.PlaylistMonitor(Notes()).run(); print("  an album already in Jellyfin is left out:", [(d["artist"], d["album"]) for d in out["downloads"]], "| searched for Silence:", "Nobody Owns Silence" in Searcher.searched)
        MODE["owned"] = False
        if DM.DiscoveryMonitor.STATE_FILE.exists(): DM.DiscoveryMonitor.STATE_FILE.unlink()
        Qbt.fail = True; Qbt.added.clear()
        out = await PM.PlaylistMonitor(Notes()).run(); print("  qBittorrent refuses:", out["downloads"], "|", out["download_note"], "| the mixes still written:", [m["note"] for m in out["mixes"].values()])
        Qbt.fail = False
        out = await PM.PlaylistMonitor(Notes(torrents=False)).run(); print("  no torrents module:", out["downloads"], "|", out["download_note"], "| the mixes still written:", [m["note"] for m in out["mixes"].values()])
        class Broken(DM.DiscoveryMonitor):
            async def fetch(self, found, per_run=2, progress=None): raise RuntimeError("boom")
        PM.DiscoveryMonitor = Broken
        out = await PM.PlaylistMonitor(Notes()).run(); print("  an unexpected error:", out["download_note"], "| the night still counts:", out["note"] == "", "| the mixes still written:", [m["note"] for m in out["mixes"].values()])
        PM.DiscoveryMonitor = DM.DiscoveryMonitor
        del os.environ["MUSIC_PLAYLISTS_DOWNLOAD"]
        out = await PM.PlaylistMonitor(Notes()).run(); print("  switched off again:", out["downloads"], "|", out["download_note"] == "")

        print("== no statistics yet ==")
        MODE["nostats"] = True
        out = await monitor.run()
        print("  notes:", {k: (m["tracks"], m["note"]) for k, m in out["mixes"].items() if k == "rediscover"}, "| the others:", {k: m["tracks"] > 0 for k, m in out["mixes"].items() if k != "rediscover"})
        MODE["nostats"] = False

        print("== listening only Jellyfin knows of ==")
        MODE["nostats"] = True
        def got(out): return {k: (m["tracks"], m["artists"], m["note"]) for k, m in out["mixes"].items()}
        PLAYED[:] = [played("Hammock", 2, 1, "a"), played("Hammock", 1, 2, "b"), played("Tycho", 50, 1), played("Aphex Twin", 9, 200), played("Carbon Based Lifeforms", 4, 90), played("Not In Library", 99, 1)]
        LOG.clear(); out = await PM.PlaylistMonitor().run()
        print("  asked of Jellyfin:", [e for e in LOG if e[0] == "played"])
        print("  after ListenBrainz's artists, one in both only once:", got(out)["favourites"])
        print("  similar no longer holds the one that moved up:", got(out)["similar"])
        print("  rediscover, without the ones played lately:", (got(out)["rediscover"][0], sorted(got(out)["rediscover"][1]), got(out)["rediscover"][2]))
        os.environ["LISTENBRAINZ_USER"] = "quiet"
        out = await PM.PlaylistMonitor().run(); print("  no listens on ListenBrainz at all:", got(out)["favourites"], "| similar:", got(out)["similar"], "| day recorded:", out["note"] == "")
        PLAYED[:] = [played("Aphex Twin", 9, 1)]
        out = await PM.PlaylistMonitor().run(); print("  only an artist without a MusicBrainz id:", {k: v[2] for k, v in got(out).items()})
        PLAYED[:] = [played("Aphex Twin", 9, 200)]
        out = await PM.PlaylistMonitor().run(); print("  only plays of long ago:", out["note"])
        os.environ["LISTENBRAINZ_USER"] = "listener"
        PLAYED[:] = [played("Hammock", 2, 1)]; MODE["lb_fail"] = True; keep = {pid: list(p["entries"]) for pid, p in PLAYLISTS.items()}
        failing = PM.PlaylistMonitor(); out = await failing.run()
        print("  ListenBrainz fails: not used instead:", out["note"], "| nothing changed:", {pid: p["entries"] for pid, p in PLAYLISTS.items()} == keep, "| tried again in:", round((failing.state["next"] - time.time()) / 60), "minutes")
        MODE["lb_fail"] = False; MODE["nostats"] = False
        lib = P.Library([{"Name": f"Band {n}", "Id": f"b{n}"} for n in range(20)])
        many = [{"name": f"Band {n}", "plays": 1, "mbid": ""} for n in range(20)]
        print("  fills the places left and no more:", [a["name"] for a in P.added_artists(many[:3] + [{"name": "Unowned", "mbid": ""}], many, lib, 5)], "| a full mix:", P.added_artists(many[:6], many, lib, 5))
        print("  a track without artists, plays or a date:", P.played_artists([{"Id": "x"}, {"Artists": ["Band 1"]}], lib, lifetime=True), P.played_since([{"Id": "x"}, {"UserData": None}], "2026"))
        PLAYED.clear()

        print("== too few tracks ==")
        keep = {pid: numbers(pid) for pid in PLAYLISTS}; MODE["few"] = True
        out = await monitor.run()
        print("  notes:", {k: (m["tracks"], m["note"]) for k, m in out["mixes"].items()}, "| nothing changed:", {pid: numbers(pid) for pid in PLAYLISTS} == keep)
        MODE["few"] = False

        print("== a setup that is not complete ==")
        for variable, value, label in [("JELLYFIN_1_USER", "", "no Jellyfin user"), ("JELLYFIN_1_USER", "Nobody", "an unknown user")]:
            saved = os.environ[variable]; os.environ[variable] = value
            out = await PM.PlaylistMonitor().run(); print(f"  {label}:", out["note"], "| mixes:", out["mixes"])
            os.environ[variable] = saved
        saved = {k: os.environ.pop(k) for k in ("JELLYFIN_1_URL", "JELLYFIN_1_API_KEY")}
        out = await PM.PlaylistMonitor().run(); print("  no Jellyfin:", out["note"])
        os.environ.update(saved)
        os.environ["LISTENBRAINZ_USER"] = "quiet"; out = await PM.PlaylistMonitor().run(); print("  no listens:", out["note"]); os.environ["LISTENBRAINZ_USER"] = "listener"
        MODE["lb_fail"] = True; failing = PM.PlaylistMonitor(); out = await failing.run()
        print("  ListenBrainz fails:", out["note"], "| tried again in:", round((failing.state["next"] - time.time()) / 60), "minutes")
        MODE["lb_fail"] = False

        print("== the schedule ==")
        runs = []
        async def counted(self): runs.append(1); self.state["day"] = self._now().date().isoformat(); return {}
        original = PM.PlaylistMonitor.run; PM.PlaylistMonitor.run = counted
        if PM.PlaylistMonitor.STATE_FILE.exists(): PM.PlaylistMonitor.STATE_FILE.unlink()
        async def at(d, h):
            monitor = PM.PlaylistMonitor(); monitor._now = lambda: day(d, h); before = len(runs); await monitor.check(); monitor.save_state(); return len(runs) - before
        print("  before the hour:", await at(15, 3), "| at the hour:", await at(15, 4), "| later the same day:", await at(15, 9), "| the next day, before the hour:", await at(16, 2), "| the next day:", await at(16, 5))
        os.environ["MUSIC_PLAYLISTS_HOUR"] = "0"; print("  hour 0, a new day:", await at(17, 0)); del os.environ["MUSIC_PLAYLISTS_HOUR"]
        os.environ["MUSIC_PLAYLISTS"] = "false"; print("  switched off:", await at(18, 12)); os.environ["MUSIC_PLAYLISTS"] = "true"
        saved = os.environ.pop("LISTENBRAINZ_TOKEN"); print("  without a ListenBrainz token:", await at(19, 12)); os.environ["LISTENBRAINZ_TOKEN"] = saved
        blocked = PM.PlaylistMonitor(); blocked.state["next"] = time.time() + 600; blocked.save_state(); blocked._now = lambda: day(20, 12); before = len(runs); await blocked.check()
        print("  waiting after a failure:", len(runs) - before)
        PM.PlaylistMonitor.run = original

        print("== the command ==")
        class Interaction:
            def __init__(self, admin=True):
                self.user = types.SimpleNamespace(id=1, guild_permissions=types.SimpleNamespace(administrator=admin)); self.log = []; self.edits = []; self.edit_original_response = self._e
                self.response = types.SimpleNamespace(defer=self._d, send_message=self._s, is_done=lambda: bool(self.log))
                self.followup = types.SimpleNamespace(send=self._f)
            async def _d(self, **k): self.log.append(("defer",))
            async def _s(self, content=None, **k): self.log.append(("send", content))
            async def _f(self, content=None, **k): self.log.append(("follow", content))
            async def _e(self, content=None, **k):
                self.edits.append(content)
                if self.log and self.log[-1][0] == "follow": self.log[-1] = ("follow", content)
                else: self.log.append(("follow", content))
        cog = MC.MusicCog(types.SimpleNamespace())
        MC.NotificationService = lambda bot: types.SimpleNamespace(routed=lambda area: None)
        if PM.PlaylistMonitor.STATE_FILE.exists(): PM.PlaylistMonitor.STATE_FILE.unlink()
        print("  subcommands:", sorted(c.name for c in MC.MusicCog.music.commands))
        i = Interaction(admin=False); await cog.mixes.callback(cog, i); print("  by a member:", i.log[0][1])
        os.environ["MUSIC_PLAYLISTS"] = "false"; i = Interaction(); await cog.mixes.callback(cog, i); print("  while off:", i.log[0][1]); os.environ["MUSIC_PLAYLISTS"] = "true"
        saved = os.environ.pop("LISTENBRAINZ_TOKEN"); i = Interaction(); await cog.mixes.callback(cog, i); print("  without a token:", i.log[0][1]); os.environ["LISTENBRAINZ_TOKEN"] = saved
        i = Interaction(); await cog.mixes.callback(cog, i); lines = i.log[1][1].split("\n")
        print("  run:", len(lines), "lines |", [line.split(":")[0] for line in lines], "|", [line.split(": ")[1].split(",")[0] for line in lines])
        MC.PROGRESS_GAP = 0
        i = Interaction(); await cog.mixes.callback(cog, i)
        print("  the reply was edited", len(i.edits) - 1, "times before the result:", [e.split("…")[0] for e in i.edits[:-1]][:3], "... | the last edit is the result:", i.edits[-1] == i.log[-1][1] and i.edits[-1].startswith("**Daily Mix"))
        steps = []
        async def record(text): steps.append(text)
        os.environ["MUSIC_PLAYLISTS_DOWNLOAD"] = "true"
        await PM.PlaylistMonitor(Notes()).run(record)
        print("  steps of a run:", steps)
        os.environ["MUSIC_PLAYLISTS_DOWNLOAD"] = "false"
        async def broken(text): raise RuntimeError("Discord says no")
        out = await PM.PlaylistMonitor(Notes()).run(broken)
        print("  a progress message that fails does not stop the run:", sorted(out["mixes"]))
        MC.PROGRESS_GAP = 1.0
        print("  text of a failure:", MC.mixes_text({"note": "Jellyfin is not set up.", "mixes": {}}), "| nothing:", MC.mixes_text({"note": "", "mixes": {}}))
    finally:
        await runner.cleanup()


asyncio.run(main())
