"""Daily Jams copied from ListenBrainz into Jellyfin: finding the newest Daily Jams among the playlists made for you, reading its tracks, matching them by artist (id, or names in the credit) and title (brackets ignored), writing the playlist in order, the short and empty cases, a failing ListenBrainz, and the setting."""
import asyncio
import logging
import os
import sys
import types

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("LISTENBRAINZ_", "MUSIC_", "JELLYFIN_"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
PORT = 18197
os.environ.update(
    LISTENBRAINZ_TOKEN="secretkey123", LISTENBRAINZ_USER="listener",
    JELLYFIN_1_URL=f"http://127.0.0.1:{PORT}/jf", JELLYFIN_1_API_KEY="jk", JELLYFIN_1_NAME="Home", JELLYFIN_1_USER="Guylian",
    MUSIC_PLAYLISTS="true", MUSIC_PLAYLISTS_SIZE="10",
)

from modules.music import playlist_monitor as PM, playlists as P
from modules.music.listenbrainz_service import ListenBrainzService
import modules.music.commands.music as MC
import isolate  # state files go to a temporary folder

PM.PlaylistMonitor.STATE_FILE = isolate.DATA / "playlists.json"
ListenBrainzService.PAUSE = 0
ListenBrainzService.RETRY_WAITS = ()
ListenBrainzService.API = f"http://127.0.0.1:{PORT}/1"
ListenBrainzService.LABS = f"http://127.0.0.1:{PORT}/labs"

EXT = "https://musicbrainz.org/doc/jspf#playlist"
TEXT = "https://musicbrainz.org/doc/jspf#track"
MODE = {"jams": "full", "lb_fail": False}
PLAYLISTS = {}
LOG = []
COUNTER = [0]


def made_for(mbid, patch, date):
    return {"playlist": {
        "identifier": f"https://listenbrainz.org/playlist/{mbid}", "date": date, "title": patch,
        "extension": {EXT: {"additional_metadata": {"algorithm_metadata": {"source_patch": patch}}}},
    }}


def track(artist, title, artist_mbids=()):
    return {"creator": artist, "title": title, "album": "x", "identifier": ["https://musicbrainz.org/recording/r"],
            "extension": {TEXT: {"artist_identifiers": [f"https://musicbrainz.org/artist/{a}" for a in artist_mbids]}}}


JAMS = {
    "old-jams": [track("Solar Fields", "Old One")],
    "new-jams": [
        track("Solar Fields", "Discovering", ["sf"]),         # by artist id
        track("Tycho", "Awake (Remastered)"),                  # by name, brackets ignored
        track("Nobody Owns", "Silence"),                       # artist not in the library
        track("Tycho feat. Hammock", "Dive [Live]"),           # a credit with two artists, found under Hammock
        track("Solar Fields", "Not In Library"),               # artist owned, track not
        track("Boards Of Canada", "Roygbiv"),
        track("Solar Fields", "discovering"),                  # the same track again: once
        track("Boards of Canada", "Dayvan Cowboy"),
        track("Hammock", "Breathturn"),
    ],
    "weekly": [track("Tycho", "Weekly")],
}
TRACKS = {
    "A1": ["Discovering", "Old One", "Unrelated"],
    "A2": ["Awake", "Weekly"],
    "A5": ["Dive", "Breathturn"],
    "A6": ["Roygbiv", "Dayvan Cowboy"],
}
ARTISTS = [
    {"Name": "Solar Fields", "Id": "A1", "ProviderIds": {"MusicBrainzArtist": "sf"}},
    {"Name": "Tycho", "Id": "A2", "ProviderIds": {}},
    {"Name": "Aphex Twin", "Id": "A4"},
    {"Name": "Hammock", "Id": "A5", "ProviderIds": {}},
    {"Name": "Boards Of Canada", "Id": "A6", "ProviderIds": {}},
]
LISTENS = [{"track_metadata": {"artist_name": "Solar Fields", "mbid_mapping": {"artist_mbids": ["sf"]}}}] * 3


async def created_for(request):
    LOG.append(("createdfor", request.match_info["user"], request.query.get("count")))
    if MODE["lb_fail"]:
        return web.Response(status=500)
    if MODE["jams"] == "none":
        return web.json_response({"playlists": [made_for("weekly", "weekly-jams", "2026-12-14T00:00:00+00:00")]})
    return web.json_response({"playlists": [
        made_for("old-jams", "daily-jams", "2026-12-19T03:00:00+00:00"),
        made_for("weekly", "weekly-jams", "2026-12-21T00:00:00+00:00"),
        made_for("new-jams", "daily-jams", "2026-12-20T03:00:00+00:00"),
    ]})


async def playlist(request):
    mbid = request.match_info["mbid"]
    LOG.append(("playlist", mbid))
    tracks = JAMS[mbid] if MODE["jams"] == "full" else JAMS[mbid][:3]
    return web.json_response({"playlist": {"title": "Daily Jams", "track": tracks}})


async def listens(request):
    return web.json_response({"payload": {"listens": LISTENS}})


async def stats(request):
    return web.Response(status=204)


async def similar(request):
    return web.json_response([])


async def users(request):
    return web.json_response([{"Name": "Guylian", "Id": "u1"}])


async def artists(request):
    return web.json_response({"Items": ARTISTS})


async def items(request):
    q = request.query
    if q.get("IncludeItemTypes") == "Playlist":
        return web.json_response({"Items": [{"Id": pid, "Name": p["name"]} for pid, p in PLAYLISTS.items()]})
    if q.get("Filters") == "IsPlayed":
        return web.json_response({"Items": []})  # Jellyfin's play counts: check_music_playlists.py
    LOG.append(("tracks", q["ArtistIds"], q["Limit"]))
    names = TRACKS.get(q["ArtistIds"], [])
    return web.json_response({"Items": [{"Id": f"{q['ArtistIds']}-{n}", "Name": n} for n in names]})


async def create(request):
    body = await request.json()
    COUNTER[0] += 1
    pid = f"pl{COUNTER[0]}"
    PLAYLISTS[pid] = {"name": body["Name"], "ids": list(body["Ids"])}
    LOG.append(("create", body["Name"], body["Ids"]))
    return web.json_response({"Id": pid})


async def playlist_items(request):
    p = PLAYLISTS.get(request.match_info["id"])
    if p is None:
        return web.Response(status=404)
    return web.json_response({"Items": [{"Id": i, "PlaylistItemId": f"{request.match_info['id']}:{i}"} for i in p["ids"]]})


async def add_items(request):
    p = PLAYLISTS[request.match_info["id"]]
    p["ids"] += [i for i in request.query["ids"].split(",") if i not in p["ids"]]
    return web.Response(status=204)


async def remove_items(request):
    p = PLAYLISTS[request.match_info["id"]]
    gone = {e.split(":", 1)[1] for e in request.query["entryIds"].split(",")}
    p["ids"] = [i for i in p["ids"] if i not in gone]
    return web.Response(status=204)


def jams_playlist():
    return next((p for p in PLAYLISTS.values() if p["name"] == "Daily Jams"), None)


async def remove_cover(request):
    LOG.append(("cover removed", request.match_info["id"]))
    return web.Response(status=204)


async def refresh(request):
    LOG.append(("cover", request.match_info["id"], dict(request.query)))
    return web.Response(status=500 if MODE.get("cover_fail") else 204)


async def main():
    app = web.Application()
    app.add_routes([
        web.get("/1/user/{user}/playlists/createdfor", created_for), web.get("/1/playlist/{mbid}", playlist),
        web.get("/1/user/{user}/listens", listens), web.get("/1/stats/user/{user}/artists", stats), web.get("/labs/similar-artists/json", similar),
        web.get("/jf/Users", users), web.get("/jf/Artists", artists), web.get("/jf/Items", items), web.post("/jf/Playlists", create),
        web.get("/jf/Playlists/{id}/Items", playlist_items), web.post("/jf/Playlists/{id}/Items", add_items), web.delete("/jf/Playlists/{id}/Items", remove_items),
        web.post("/jf/Items/{id}/Refresh", refresh), web.delete("/jf/Items/{id}/Images/Primary", remove_cover),
    ])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    try:
        print("== matching, no network ==")
        library = P.Library(ARTISTS)
        print("  title key:", P.title_key("Awake (Remastered) [Live]"), "|", P.title_key("(Intro)"))
        print("  credit 'Tycho feat. Hammock':", [a["Name"] for a in P.credited({"artist": "Tycho feat. Hammock"}, library)])
        print("  credit by id beats the name:", [a["Name"] for a in P.credited({"artist": "Someone Else", "artist_mbids": ["sf"]}, library)])
        print("  no part of a name:", [a["Name"] for a in P.credited({"artist": "Tychonic"}, library)])

        print("== reading Daily Jams from ListenBrainz ==")
        tracks = await ListenBrainzService().daily_jams()
        print("  read:", [x[0] for x in LOG if x[0] in ("createdfor", "playlist")], "| the newest:", LOG[-1][1])
        print("  tracks:", len(tracks), "| first:", tracks[0])
        MODE["jams"] = "none"
        print("  none made yet:", await ListenBrainzService().daily_jams())
        MODE["jams"] = "full"

        print("== the nightly run ==")
        LOG.clear()
        outcome = await PM.PlaylistMonitor().run()
        jams = outcome["mixes"]["jams"]
        print("  mix:", jams["tracks"], "tracks |", jams["note"])
        print("  artists:", jams["artists"], "| missing:", jams["missing"])
        print("  in Jellyfin, in order:", jams_playlist()["ids"])
        print("  tracks read per artist:", sorted({(x[1], x[2]) for x in LOG if x[0] == "tracks" and x[2] == "1000"}))
        print("  stored id:", PM.PlaylistMonitor().state["ids"].get("jams") is not None)
        print("  /music mixes line:", MC.mixes_text({"mixes": {"jams": jams}}).splitlines())

        print("== again: refilled, not made twice ==")
        outcome = await PM.PlaylistMonitor().run()
        print("  note:", outcome["mixes"]["jams"]["note"], "| playlists named Daily Jams:", sum(p["name"] == "Daily Jams" for p in PLAYLISTS.values()))

        print("== too few owned ==")
        MODE["jams"] = "short"
        before = list(jams_playlist()["ids"])
        outcome = await PM.PlaylistMonitor().run()
        print("  note:", outcome["mixes"]["jams"]["note"], "| left as it was:", jams_playlist()["ids"] == before)

        print("== none made yet ==")
        MODE["jams"] = "none"
        outcome = await PM.PlaylistMonitor().run()
        print("  note:", outcome["mixes"]["jams"]["note"])
        MODE["jams"] = "full"

        print("== ListenBrainz fails for Daily Jams ==")
        MODE["lb_fail"] = True
        monitor = PM.PlaylistMonitor()
        outcome = await monitor.run()
        print("  failed:", outcome["mixes"]["jams"].get("failed"), "| tried again later:", monitor.state["next"] > 0)
        MODE["lb_fail"] = False

        print("== turned off ==")
        os.environ["MUSIC_PLAYLISTS_DAILY_JAMS"] = "false"
        LOG.clear()
        outcome = await PM.PlaylistMonitor().run()
        print("  jams in the outcome:", "jams" in outcome["mixes"], "| asked ListenBrainz:", any(x[0] == "createdfor" for x in LOG))
        del os.environ["MUSIC_PLAYLISTS_DAILY_JAMS"]
    finally:
        await runner.cleanup()


asyncio.run(main())
