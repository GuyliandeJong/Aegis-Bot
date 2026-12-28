"""The music rotation: off by default, the notice before a deletion, liked albums and songs and /music keep, everything that must stop a deletion, a torrent that is gone, the seeding cleanup and the commands."""
import asyncio
import json
import logging
import os
import sys
import types
from datetime import datetime, timedelta

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("LISTENBRAINZ_", "MUSIC_", "JELLYFIN_", "SEED_"))]:
    del os.environ[name]
PORT = 18207
os.environ.update(JELLYFIN_1_URL=f"http://127.0.0.1:{PORT}/jf", JELLYFIN_1_API_KEY="jk", JELLYFIN_1_NAME="Home", JELLYFIN_1_USER="Guylian")

import isolate
from modules.music import rotation as R, rotation_monitor as RM
from modules.torrents import held_torrents
from modules.torrents.torrent import cleanup as CL
import modules.music.commands.music as MC

R.KEEP_FILE, R.STATE_FILE, R.PICKS_FILE = (isolate.DATA / n for n in ("keep.json", "rotation.json", "picks.json"))
RM.RotationMonitor.PAUSE = 0
NOW = datetime(2026, 12, 28, 12, 30)
CLOCK = [NOW]
RM.RotationMonitor._now = staticmethod(lambda: CLOCK[0])
RM.time = types.SimpleNamespace(time=lambda: CLOCK[0].timestamp())
MODE = {"likes_fail": False, "albums_fail": False, "qb_fail": False}
LIKED, LOG = [], []
NAMES = ["old", "new", "song", "album", "hand", "gone", "moved", "part", "unknown", "loose"]
TORRENTS, PICKS, ALBUMS = [], [], []


def path(name): return f"/media/Music/Artist - {name} [FLAC]"


def reset(ages):
    """One pick for each name, that many days old, all in qBittorrent and Jellyfin."""
    TORRENTS.clear(); PICKS.clear(); ALBUMS.clear(); LIKED.clear(); LOG.clear(); CLOCK[0] = NOW
    for f in (R.KEEP_FILE, R.STATE_FILE): f.unlink(missing_ok=True)
    for name, age in ages.items():
        PICKS.append({"artist": "Artist", "album": name, "hash": f"h-{name}", "size": 1, "because": [], "time": (NOW - timedelta(days=age)).timestamp()})
        TORRENTS.append({"hash": f"H-{name}".upper(), "name": name, "category": "Music", "progress": 1, "ratio": 5, "seeding_time": 1, "save_path": "/storage/Music", "content_path": f"/storage/Music/Artist - {name} [FLAC]"})
        ALBUMS.append({"Id": name, "Type": "MusicAlbum", "Name": name, "AlbumArtist": "Artist", "Path": path(name)})
    R.PICKS_FILE.write_text(json.dumps({"picked": PICKS}))


def song(name): return {"Type": "Audio", "Name": f"Song of {name}", "Album": name, "AlbumArtist": "Artist", "Path": path(name) + "/CD1/01.flac"}
def torrent(name): return next(t for t in TORRENTS if t["name"] == name)


class Qbt:
    async def get_torrents(self, **k):
        if MODE["qb_fail"]: raise RuntimeError("down")
        return list(TORRENTS)
    async def delete_torrent(self, info_hash, delete_files=False):
        LOG.append(("delete", info_hash, delete_files)); TORRENTS[:] = [t for t in TORRENTS if t["hash"].lower() != info_hash]
    async def close(self): pass


RM.QBittorrentService = Qbt


class Notes:
    ok = True
    def __init__(self): self.sent = []
    async def info(self, title, description, **k):
        if not Notes.ok: return None
        self.sent.append(description); self.kwargs = k
        return object()


async def users(request): return web.json_response([{"Name": "Guylian", "Id": "u1"}])


async def items(request):
    q = request.query
    if q.get("Filters") == "IsFavorite":
        LOG.append(("likes", q["UserId"], q["IncludeItemTypes"], q["Fields"]))
        return web.Response(status=500) if MODE["likes_fail"] else web.json_response({"Items": LIKED})
    return web.Response(status=500) if MODE["albums_fail"] else web.json_response({"Items": ALBUMS})


async def rescan(request):
    LOG.append(("rescan",)); return web.Response(status=204)


async def day(days=0, notes=None):
    """A day passes and the monitor looks; what it deleted."""
    CLOCK[0] += timedelta(days=days)
    before = len(LOG)
    await RM.RotationMonitor(notes or Notes()).check()
    return [e[1][2:] for e in LOG[before:] if e[0] == "delete"]


class Reply:
    def __init__(self, admin=True):
        self.user = types.SimpleNamespace(guild_permissions=types.SimpleNamespace(administrator=admin), id=1)
        self.text = None; me = self
        class Response:
            async def send_message(s, text, ephemeral=False): me.text = text
            async def defer(s, ephemeral=False): pass
            def is_done(s): return False
        self.response = Response()
    async def edit_original_response(self, content): self.text = content


async def main():
    app = web.Application()
    app.add_routes([web.get("/jf/Users", users), web.get("/jf/Items", items), web.post("/jf/Library/Refresh", rescan)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    try:
        print("== the setting ==")
        out = []
        for value in ("", "0", "-5", "abc", "3", "30", "9999"):
            os.environ["MUSIC_ROTATE_DAYS"] = value; out.append((value, R.days()))
        print("  days:", out)
        os.environ["MUSIC_ROTATE_DAYS"] = "0"; reset({"old": 90})
        print("  off: deleted", await day(), await day(4), "| asked anything:", bool(LOG), "| held:", R.held())
        os.environ["MUSIC_ROTATE_DAYS"] = "30"

        print("== a notice first ==")
        reset({"old": 90, "new": 5}); notes = Notes()
        print("  first day deletes:", await day(0, notes), "| said:", len(notes.sent), "| old named:", "old" in notes.sent[0], "| new named:", "— new" in notes.sent[0], "| not muted:", notes.kwargs == {"exempt": True})
        print("  the same day again:", await day(0, notes), len(notes.sent), "| before three days:", await day(2, notes), len(notes.sent))
        print("  after three days:", await day(1, notes), "| with its files:", [e for e in LOG if e[0] == "delete"], "| Jellyfin rescans after:", LOG[-1] == ("rescan",), "|", notes.sent[-1])
        print("  recorded:", list(R.state()["removed"]), "| the pick is still known, so it is not downloaded again:", len(R.picks()) == 2)
        print("  asked for the likes of:", next(e for e in LOG if e[0] == "likes"))
        reset({"new": 28}); print("  announced before its time is over:", await day(), list(R.state()["notice"]), "| on the last day not too early:", await day(1), "| then:", await day(2))
        reset({"old": 90}); Notes.ok = False; await day(); Notes.ok = True
        print("  a notice that was not posted does not count:", R.state()["notice"], await day(4), list(R.state()["notice"]))
        reset({f"n{i}": 90 for i in range(20)}); notes = Notes(); await day(0, notes)
        print("  many at once:", len(R.state()["notice"]), "announced, all in the message:", notes.sent[0].count("•"), "| the next day:", (await day(1, notes), len(R.state()["notice"]))[1])

        print("== what stays ==")
        reset({n: 90 for n in ("old", "song", "album", "hand")}); await day()
        LIKED.extend([song("song"), {**ALBUMS[2]}]); R.keep(PICKS[3], 1)
        print("  a liked song, a liked album, /music keep:", await day(4), "deleted")
        LIKED.clear(); R.unkeep("h-hand")
        print("  no longer liked: announced again first:", await day(1), "| then:", await day(4))
        reset({"old": 90}); TORRENTS.append({"hash": "MINE", "name": "mine", "category": "Music", "progress": 1, "content_path": "/storage/Music/Mine", "save_path": "/storage/Music"}); await day(); await day(4)
        print("  a torrent of your own is still there:", [t["name"] for t in TORRENTS])

        print("== nothing is deleted on a guess ==")
        for what in ("likes_fail", "qb_fail", "albums_fail"):
            reset({"old": 90}); await day(); MODE[what] = True
            gone = await day(4); state = R.state(); MODE[what] = False
            print(f"  {what}:", gone, "| again in an hour:", state["next"] > CLOCK[0].timestamp())
        os.environ["JELLYFIN_1_USER"] = ""; reset({"old": 90}); print("  no Jellyfin user:", await day(), R.state()["notice"]); os.environ["JELLYFIN_1_USER"] = "Guylian"
        reset({n: 90 for n in ("part", "unknown", "loose")}); await day()
        torrent("part")["progress"] = 0.5; ALBUMS[:] = [a for a in ALBUMS if a["Name"] != "unknown"]; torrent("loose")["content_path"] = "/storage/Music"
        print("  not complete, not in Jellyfin, no folder of its own:", await day(4))
        reset({"old": 90}); await day(); R.KEEP_FILE.write_text("{broken")
        print("  the list of kept albums cannot be read:", await day(4))
        reset({"old": 90}); await day(); real = Qbt.get_torrents
        async def slow(self, **k): R.keep(PICKS[0], 1); return await real(self, **k)
        Qbt.get_torrents = slow; print("  kept while it runs:", await day(4), list(R.kept())); Qbt.get_torrents = real

        print("== torrents that are gone ==")
        reset({"gone": 90, "moved": 90, "old": 90}); TORRENTS[:] = [t for t in TORRENTS if t["name"] != "gone"]; torrent("moved")["category"] = "Keep"; notes = Notes()
        await day(0, notes); print("  said once:", notes.sent[0].split("**Stay for good**")[1].split("\n")[1:], "| deleted later:", await day(4, notes), "| said again:", "Stay for good" in notes.sent[-1])
        reset({"old": 90}); TORRENTS.clear(); await day(); print("  an empty list from qBittorrent:", R.state()["stays"])

        print("== the seeding cleanup ==")
        reset({"old": 40, "hand": 40}); R.keep(PICKS[1], 1); TORRENTS.append({"hash": "MINE", "name": "mine", "progress": 1, "ratio": 9})
        shown = lambda: [t["name"] for t in CL.finished_torrents(held_torrents.without_held(TORRENTS))]
        print("  offered:", shown()); os.environ["MUSIC_ROTATE_DAYS"] = "0"; print("  offered with the rotation off:", shown()); os.environ["MUSIC_ROTATE_DAYS"] = "30"

        print("== the commands ==")
        MC.is_admin = lambda user: user.guild_permissions.administrator
        cog = MC.MusicCog(types.SimpleNamespace()); reset({"old": 90, "new": 5}); r = Reply()
        choices = await cog.keep_choices(r, "NEW"); print("  choices for 'NEW':", [(x.name, x.value) for x in choices])
        await cog.keep.callback(cog, r, "h-new"); print("  keep:", r.text, "| choice now:", (await cog.keep_choices(r, "new"))[0].name)
        state, kept = R.state(), R.kept(); print("  in /music picks:", [RM.due_text(p, state, kept).split("<")[0] for p in PICKS])
        await cog.keep.callback(cog, r, "h-new", True); print("  undo:", r.text, R.kept())
        await cog.keep.callback(cog, r, "typed"); print("  not from the list:", r.text)
        r = Reply(admin=False); await cog.keep.callback(cog, r, "h-new"); print("  not an administrator:", r.text, R.kept())
        r = Reply(); await cog.kept.callback(cog, r); print("  kept, nothing yet:", r.text)
        LIKED.extend([song("song"), {**song("song"), "Name": "Other"}, {**ALBUMS[0]}]); R.keep(PICKS[1], 1)
        await cog.kept.callback(cog, r); print("  kept:", r.text.split("\n"))
        MODE["likes_fail"] = True; await cog.kept.callback(cog, r); print("  Jellyfin down:", r.text); MODE["likes_fail"] = False
        LIKED[:] = [{**song(f"album number {i}"), "Name": "x" * 60} for i in range(60)]; await cog.kept.callback(cog, r); print("  a long list fits:", len(r.text) < 2000, "|", r.text.split("\n")[-1])
    finally:
        await runner.cleanup()


asyncio.run(main())
