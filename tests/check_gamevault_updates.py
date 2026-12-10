"""GameVault update tracking with fake services: versions and builds in names, the placeholder, what counts as newer, the library grouped by game, the baseline, which games are followed (play states, pins, mutes), the Jackett check (matching, nobody seeding, failures), the weekly monitor (off by default, once a week, each release once, buttons, auto-download only when sure) and the /gamevault track, untrack, tracking and updates commands."""
import asyncio
import logging
import os
import sys
import tempfile
import types
from datetime import datetime, timezone
from pathlib import Path

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("GAMEVAULT_", "JACKETT_", "PC_GAMES"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
os.environ.update(GAMEVAULT_URL="http://gamevault.example.test", GAMEVAULT_API_KEY="k", JACKETT_URL="http://jackett.example.test", JACKETT_API_KEY="k")

import discord
from modules.gamevault import tracking, update_engine, update_monitor as UM, versions as V
from modules.gamevault.update_view import UpdatesView
import modules.gamevault.commands.gamevault as GCmd
import isolate  # state files go to a temporary folder

tracking.STATE_FILE = isolate.DATA / "gamevault_tracking.json"
update_engine.PAUSE = 0
WORK = Path(tempfile.mkdtemp(prefix="gv-updates-", dir=str(isolate.DATA)))


def day(text): return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
def rfc(text): return day(text).strftime("%a, %d %b %Y %H:%M:%S +0000")


def release(title, date="2026-11-28", seeders=5, uploader="someone", size=10 * 1024 ** 3, info_hash=None):
    return {"title": title, "publish_date": rfc(date), "seeders": seeders, "uploader": uploader, "size": size,
            "info_hash": info_hash if info_hash is not None else f"hash-{title}", "magnet": f"magnet:?xt={title}", "source_url": f"http://x.example.test/{title}"}


def game(number, title, path, added="2026-11-24", metadata_title=None):
    item = {"id": number, "title": title, "created_at": added + "T10:00:00.000Z", "file_path": path}
    if metadata_title:
        item["metadata"] = {"title": metadata_title}
    return item


GAMES = [
    game(1, "Final Fantasy XVI", "/files/Final Fantasy XVI (v1.0.0).zip", metadata_title="Final Fantasy XVI"),
    game(2, "setup moonstone island", "/files/Moonstone_Island_1.5.2194.8_(81108)_win_gog/setup_moonstone_island_1.5.2194.8_(64bit)_(81108).exe"),
    game(3, "setup moonstone island dlc", "/files/Moonstone_Island_1.5.2194.8_(81108)_win_gog/setup_moonstone_island_dlc_1.5.2194.8_(64bit)_(81108).exe"),
    game(4, "Scritchy Scratchy", "/files/Scritchy Scratchy (v1.0.18d).zip"),
    game(5, "Hades II", "/files/Hades II (v1.0.0).zip"),
    game(6, "Stoneshard", "/files/Stoneshard (v0.9.1).zip"),
    game(7, "Brotato + Abysmal Terrors", "/files/Brotato + Abysmal Terrors (v.1.1.15.4).zip"),
]
PROGRESS = [{"user": "alex", "game_id": 1, "state": "PLAYING"}, {"user": "alex", "game_id": 4, "state": "COMPLETED"}, {"user": "alex", "game_id": 2, "state": "INFINITE"},
            {"user": "sam", "game_id": 5, "state": "PLAYING"}, {"user": "alex", "game_id": 5, "state": "UNPLAYED"}]
RELEASES = {
    "Final Fantasy XVI": [release("Final.Fantasy.XVI.Complete.Edition.v1.2.0-InsaneRamZes"), release("Final.Fantasy.XVI.v1.0.0-Group"), release("Final Fantasy XV Windows Edition", seeders=99), release("Final.Fantasy.XVI.v1.3.0-Dead", seeders=0)],
    "Moonstone Island": [release("Moonstone Island Build 99999 [GOG]", seeders=3), release("Moonstone Island v1.4.0-Group")],
    "Hades II": [release("Hades II v1.1.0-Group", date="2026-11-20")],
    "Brotato": [release("Brotato v1.1.16.0-Group", date="2026-11-27"), release("Brotato Abysmal Terrors DLC v1.1.15.4", date="2026-11-01")],
    "Stoneshard": [release("Stoneshard v0.9.1-Group"), release("Stoneshard v0.10.0-Group", date="2026-11-25"), release("[PS4] Stoneshard [EUR] [Multi+RUS] [v0.11.0]", date="2026-11-27", seeders=50)],
}
TORRENTS = [{"name": "Final.Fantasy.XVI.Complete.Edition-InsaneRamZes", "added_on": day("2026-11-01").timestamp(), "hash": "oldhash"}]


class FakeGV:
    configured = True
    async def library(self): return GAMES
    async def progresses(self): return PROGRESS


class FakeJackett:
    searched = []
    fail = False
    async def search(self, query):
        FakeJackett.searched.append(query)
        if FakeJackett.fail:
            raise RuntimeError("down")
        return RELEASES.get(query, []), {}
    async def close(self): pass


class FakeQbt:
    added = []
    fail = False
    async def get_torrents(self): return TORRENTS
    async def add_torrent(self, magnet_url, category):
        if FakeQbt.fail:
            raise RuntimeError("no")
        FakeQbt.added.append((magnet_url, category)); return f"newhash{len(FakeQbt.added)}"
    async def close(self): pass


UM.GameVaultService = FakeGV; UM.JackettService = FakeJackett; UM.QBittorrentService = FakeQbt
GCmd.GameVaultService = FakeGV
UM.remember = lambda torrent_hash, user_id: REMEMBERED.append((torrent_hash, user_id))
REMEMBERED = []


class Notes:
    def __init__(self): self.sent = []; self.bot = types.SimpleNamespace(get_cog=lambda name: SEARCHES)
    async def info(self, title, description="", **k): self.sent.append((title, description, k)); return types.SimpleNamespace(id=1)


class Searches:
    def __init__(self): self.calls = []
    async def _search(self, interaction, query, category, skip_jellyfin=False, note=None): self.calls.append((query, category, skip_jellyfin, note))


SEARCHES = Searches()


class Interaction:
    def __init__(self, admin=True, values=None):
        self.user = types.SimpleNamespace(id=1, display_name="t", display_avatar=types.SimpleNamespace(url="https://cdn.example.test/a.png"), guild_permissions=types.SimpleNamespace(administrator=admin))
        self.data = {"values": values or []}
        self.log = []
        self.files = []
        self.response = types.SimpleNamespace(defer=self._defer, send_message=self._send, is_done=lambda: any(entry[0] in ("defer", "send") for entry in self.log))
        self.followup = types.SimpleNamespace(send=self._follow)
    async def _defer(self, **k): self.log.append(("defer",))
    async def _send(self, content=None, **k): self.log.append(("send", content))
    async def _follow(self, content=None, **k):
        # Like discord.py: a view must be a View, never None (leave it out).
        if "view" in k and not isinstance(k["view"], discord.ui.View):
            raise TypeError(f"expected view parameter to be of type View or LayoutView, not {k['view'].__class__.__name__}")
        self.files.append(k.get("file"))
        self.log.append(("follow", content, k.get("embed"), k.get("view")))
    async def original_response(self): return types.SimpleNamespace(id=7)


def text(embed): return embed.description.replace("\n", " / ")
def titles_of(checks): return [(c.title, [(x.confidence, x.label()) for x in c.candidates]) for c in checks]


async def main():
    print("== versions in names ==")
    for name in ("Game.Name.v1.2.3-Group", "Game Name (v1.04) [FitGirl Repack]", "Hades II Build 20598772-RUNE", "Slime_Rancher_1.4.4-win-hotfix_(85605)_win_gog", "Game 2025 Deluxe", "setup_moonstone_island_1.5.2194.8_(64bit)_(81108).exe"):
        print(f"  {name:56} -> {V.versions_in(name)}")
    print("  have, placeholder only:", V.have_version(["Final Fantasy XVI (v1.0.0).zip"]))
    print("  have, the torrent name has a real version:", V.have_version(["Final Fantasy XVI (v1.0.0).zip", "Final.Fantasy.XVI.v1.0.2-Group"]))
    print("  have, a GOG installer:", V.have_version(["setup_x_1.5.2194.8_(64bit)_(81108).exe"]).describe(), "| a build:", V.have_version(["Hades II Build 20598772"]).describe(), "| nothing:", V.have_version(["Plain"]).describe())

    print("\n== what counts as newer ==")
    base = day("2026-11-20")
    results = [release("Game v1.2.0-G", seeders=5), release("Game v1.0.0-G"), release("Game Build 123", date="2026-11-29", seeders=9), release("Game Deluxe"), release("Game v1.5.0-G", date="2026-10-01")]
    for have in (V.Have("version", (1, 0, 0)), V.Have("placeholder", None), V.Have("build", (100,)), V.Have("none", None)):
        print(f"  you have {have.describe():20} -> {[(c.confidence, c.label()) for c in V.assess(have, base, results)]}")
    print("  no baseline date, only comparable versions count:", [(c.confidence, c.label()) for c in V.assess(V.Have("none", None), None, results)])
    print("  best first, then seeders:", [(c.label(), c.result["seeders"]) for c in V.assess(V.Have("version", (1, 0)), base, [release("G v1.2.0-A", seeders=1), release("G v1.2.0-B", seeders=9), release("G v1.3.0-C", seeders=0)])])

    print("\n== versions of another kind or length ==")
    when = day("2026-11-01")
    one = lambda title: release(title)
    for have, name in [(V.Have("version", (1, 0, 20385)), "[PS4] Game [1.03]"), (V.Have("version", (1, 0, 3)), "Craftomation (v2026.08.20)"), (V.Have("version", (1, 5, 2194, 8)), "Moonstone v1.4.0"),
                       (V.Have("version", (1, 5, 2194, 8)), "Moonstone v1.6.0"), (V.Have("version", (1, 5, 2194, 8)), "Moonstone v1.5.2194.9"), (V.Have("version", (0, 9, 1)), "Stoneshard 0.9.4.25"),
                       (V.Have("version", (1, 0, 3)), "Game v1.0.4"), (V.Have("version", (1, 2, 0)), "Game v1.2.0"), (V.Have("version", (1, 2, 0)), "Game v1.1.9"), (V.Have("version", (2026, 8, 1)), "Game v2026.09.15")]:
        print(f"  you have {have.describe():14} release {name:28} -> {[(c.confidence, c.label()) for c in V.assess(have, when, [one(name)])]}")
    print("  schemes:", [V.scheme(v) for v in ((2026, 8, 20), (1, 0, 3), (2026, 13, 1), (1, 5), (2026,))], "| comparable:", [V.comparable(a, b) for a, b in (((1, 0, 3), (1, 0, 4)), ((1, 0, 3), (1, 3)), ((1, 0, 3), (2026, 8, 20)))])

    print("\n== console releases ==")
    for title, query in [("[PS4] Bomb Rush Cyberfunk [EUR] [Multi+RUS] [1.03]", "Bomb Rush Cyberfunk"), ("Bomb Rush Cyberfunk v1.0.20385-Group", "Bomb Rush Cyberfunk"), ("Hades II (Nintendo Switch) NSW", "Hades II"),
                         ("Xbox One Game", "Game"), ("Switch Galaxy Ultra v1.2", "Switch Galaxy Ultra"), ("Game [PS5] [1.0]", "Game")]:
        print(f"  {title[:50]:50} searching {query!r:22} -> {update_engine.is_console(title, query)}")

    print("\n== search text ==")
    for title in ("Brotato + Abysmal Terrors", "Brotato + Abysmal Terrors (v.1.1.15.4)", "Dungeons + Dragons", "Hades II (2024)", "Cyberpunk.2077.v2.1-GOG"):
        print(f"  {title!r:46} -> {update_engine.search_query(title)!r}")

    print("\n== releases you already have ==")
    mine = [{"name": "Stoneshard.v0.10.0-Group", "added_on": day("2026-11-20").timestamp(), "hash": "ownedhash"}]
    RELEASES["Stoneshard"].extend([release("Stoneshard.v0.10.0-Group", info_hash="otherhash"), release("Stoneshard v0.12.0-Other", info_hash="ownedhash"), release("Stoneshard v0.12.0-New", date="2026-11-26", info_hash="fresh")])
    check = await update_engine.check_entry("stoneshard", update_engine.group_library(GAMES)["stoneshard"], FakeJackett(), mine, str(WORK))
    print("  the same name and the same hash are dropped:", [(c.confidence, c.result["title"][:28]) for c in check.candidates], "| releases back:", check.found)
    del RELEASES["Stoneshard"][-3:]

    print("\n== the library by game ==")
    entries = update_engine.group_library(GAMES)
    for key, entry in entries.items():
        print(f"  {key:22} {entry['title']:22} files {len(entry['files'])} ids {entry['ids']} installers: {entry['installer']}")

    print("\n== the baseline ==")
    print("  a matching torrent:", update_engine.baseline(entries["final fantasy 16"], TORRENTS, str(WORK))[1:], "|", update_engine.baseline(entries["final fantasy 16"], TORRENTS, str(WORK))[0].date())
    (WORK / "Hades II (v1.0.0).zip").write_text("x"); os.utime(WORK / "Hades II (v1.0.0).zip", (day("2026-10-02").timestamp(),) * 2)
    print("  a file in the games folder:", update_engine.baseline(entries["hades 2"], [], str(WORK))[1:], "|", update_engine.baseline(entries["hades 2"], [], str(WORK))[0].date())
    print("  neither:", update_engine.baseline(entries["stoneshard"], [], str(WORK / "missing"))[1:], "|", update_engine.baseline(entries["stoneshard"], [], str(WORK / "missing"))[0].date())
    print("  search text without a year:", update_engine.search_query("Hades II (2024)"), "|", update_engine.search_query("Cyberpunk.2077.v2.1-GOG"))

    print("\n== which games are followed ==")
    for label, user, states, modes in [("no user set", "", None, {}), ("user alex", "alex", None, {}), ("user ALEX, case does not matter", "ALEX", None, {}), ("states set to completed", "alex", "COMPLETED", {}),
                                       ("a pin", "alex", None, {"stoneshard": "pinned"}), ("a mute wins over a state", "alex", None, {"final fantasy 16": "ignored"}), ("a pin for a game that is gone", "", None, {"gone": "pinned"})]:
        os.environ["GAMEVAULT_TRACK_USER"] = user
        os.environ.pop("GAMEVAULT_TRACK_STATES", None)
        if states: os.environ["GAMEVAULT_TRACK_STATES"] = states
        state = tracking.load(); state["modes"] = dict(modes)
        print(f"  {label:34} -> {tracking.tracked(entries, PROGRESS, state)}")
    os.environ["GAMEVAULT_TRACK_USER"] = "alex"; os.environ.pop("GAMEVAULT_TRACK_STATES", None)

    print("\n== one game ==")
    FakeJackett.searched.clear()
    check = await update_engine.check_entry("final fantasy 16", entries["final fantasy 16"], FakeJackett(), TORRENTS, str(WORK))
    print("  searched:", check.searched, "| matching:", check.matched, "| you have:", check.have.describe(), "from", check.source)
    print("  candidates:", [(x.confidence, x.label(), x.result["title"][:40]) for x in check.candidates])
    FakeJackett.fail = True
    check = await update_engine.check_entry("stoneshard", entries["stoneshard"], FakeJackett(), [], str(WORK))
    print("  the search fails:", check.error, "| candidates:", check.candidates)
    FakeJackett.fail = False
    check = await update_engine.check_entry("stoneshard", entries["stoneshard"], FakeJackett(), [], str(WORK))
    entries_now = update_engine.group_library(GAMES)
    check = await update_engine.check_entry("brotato abysmal terrors", entries_now["brotato abysmal terrors"], FakeJackett(), [], str(WORK))
    print("  a game and its DLC in one title is searched by the game:", check.searched, "| matching:", check.matched, "| you have:", check.have.describe(), "|", [(c.confidence, c.label()) for c in check.candidates])
    print("  a console release is left out:", [x.result["title"][:30] for x in check.candidates], "| releases back:", check.found, "| matching:", check.matched)
    FakeJackett.fail = False

    print("\n== the weekly monitor ==")
    notes = Notes(); mon = UM.UpdateMonitor(notes); FakeJackett.searched.clear()
    await mon.check(); print("  off by default ->", len(notes.sent), "message(s) | searches:", len(FakeJackett.searched))
    os.environ["GAMEVAULT_UPDATE_CHECKS"] = "true"
    FakeJackett.searched.clear()
    await mon.check()
    print("  on: searched", sorted(FakeJackett.searched), "| messages:", len(notes.sent))
    title, description, extra = notes.sent[0]
    print("  title:", title, "| exempt from quiet hours:", extra["exempt"], "| components:", [type(i).__name__ for i in extra["view"].children])
    print("  text:", description.replace("\n", " / ")[:700])
    print("  buttons, a pair per game:", [i.label for i in extra["view"].children])
    FakeJackett.searched.clear(); await mon.check()
    print("  the next hour ->", len(notes.sent), "message(s) | searches:", len(FakeJackett.searched), "| last_run kept:", tracking.load()["last_run"] > 0)
    state = tracking.load(); state["last_run"] = 0; tracking.save(state)
    await mon.check(); print("  a week later, nothing new since ->", len(notes.sent), "message(s) (each release is announced once)")
    RELEASES["Final Fantasy XVI"].append(release("Final.Fantasy.XVI.v1.4.0-Group", date="2026-11-30"))
    state = tracking.load(); state["last_run"] = 0; tracking.save(state)
    await mon.check(); print("  a new release appears ->", len(notes.sent), "message(s) |", notes.sent[-1][1].replace("\n", " / ")[:160])

    print("\n== the buttons ==")
    long_check = update_engine.Check(key="x" * 300, title="T" * 300, have=V.Have("none", None), baseline=None, source="GameVault", torrent_name="", searched="x")
    view = notes.sent[0][2]["view"]
    names = list(view.games.values())
    UV_ONE = UpdatesView(notes.bot, [names[0]])
    print("  one game:", [b.label for b in UV_ONE.children], "| several:", [b.label for b in view.children])
    print("  long titles fit in a label:", all(len(b.label) <= 80 for b in UpdatesView(notes.bot, [long_check, long_check]).children), "| ten games at most:", len(UpdatesView(notes.bot, [long_check] * 14).children), "buttons")
    i = Interaction(); await view.children[0].callback(i)
    print("  show the releases of", names[0].title, "->", SEARCHES.calls)
    print("  the note on top says what you have:", SEARCHES.calls[-1][3])
    long_files = update_engine.Check(key="k", title="Game", have=V.Have("version", (1, 2, 0)), baseline=day("2026-11-19"), source="file date", torrent_name="", searched="Game", files=["Game (v1.2.0).7z", "Game extra.zip", "b.zip", "c.zip"])
    from modules.gamevault.update_view import have_note
    print("  with several files:", have_note(long_files))
    print("  nothing known:", have_note(update_engine.Check(key="k", title="G", have=V.Have("none", None), baseline=None, source="GameVault", torrent_name="", searched="G")))
    i = Interaction(admin=False); await view.children[1].callback(i)
    print("  a member stops tracking ->", i.log, "| muted:", tracking.load()["modes"])
    i = Interaction(); await view.children[3].callback(i)
    print("  an administrator stops tracking the second game ->", i.log, "| muted:", tracking.load()["modes"])
    state = tracking.load(); tracking.set_mode(state, names[1].key, None); tracking.save(state)

    print("\n== automatic download ==")
    for label, flag in (("off", "false"), ("on", "true")):
        os.environ["GAMEVAULT_UPDATE_AUTO_DOWNLOAD"] = flag
        os.environ["GAMEVAULT_TRACK_USER"] = ""; FakeQbt.added.clear(); REMEMBERED.clear()
        state = tracking.load(); state["games"] = {}; state["modes"] = {k: "pinned" for k in ("final fantasy 16", "moonstone island", "stoneshard", "hades 2")}; state["last_run"] = 0; tracking.save(state)
        notes = Notes(); await UM.UpdateMonitor(notes).check()
        print(f"  {label:3} -> added: {[(url[:40], cat) for url, cat in FakeQbt.added]} | remembered for: {REMEMBERED} | notes in the message: {[l for l in notes.sent[0][1].splitlines() if 'qBittorrent' in l]}")
    state = tracking.load()
    print("  downloads recorded:", {k: [(d['title'], d['version']) for d in v.get('downloads', {}).values()] for k, v in state["games"].items() if v.get("downloads")})
    FakeQbt.fail = True; FakeQbt.added.clear()
    state["games"] = {}; state["last_run"] = 0; tracking.save(state)
    notes = Notes(); await UM.UpdateMonitor(notes).check()
    print("  qBittorrent refuses ->", [l for l in notes.sent[0][1].splitlines() if "qBittorrent" in l], "| announced anyway:", len(notes.sent))
    FakeQbt.fail = False
    os.environ["GAMEVAULT_UPDATE_AUTO_DOWNLOAD"] = "true"
    TORRENTS.append({"name": "x", "added_on": 0, "hash": "hash-Stoneshard v0.10.0-Group"})
    state["games"] = {}; state["last_run"] = 0; tracking.save(state); FakeQbt.added.clear()
    notes = Notes(); await UM.UpdateMonitor(notes).check()
    print("  the release is already in qBittorrent -> it is not a candidate at all: messages mention it:", any("Stoneshard" in n[1] for n in notes.sent), "| added:", len(FakeQbt.added))
    TORRENTS.pop(); os.environ["GAMEVAULT_UPDATE_AUTO_DOWNLOAD"] = "false"; os.environ["GAMEVAULT_TRACK_USER"] = "alex"

    print("\n== without Jackett ==")
    saved = os.environ.pop("JACKETT_URL")
    state = tracking.load(); state["last_run"] = 0; tracking.save(state)
    notes = Notes(); FakeJackett.searched.clear(); await UM.UpdateMonitor(notes).check()
    print("  JACKETT_URL empty -> messages:", len(notes.sent), "| searches:", len(FakeJackett.searched), "| last_run untouched:", tracking.load()["last_run"] == 0)
    os.environ["JACKETT_URL"] = saved

    print("\n== /gamevault commands ==")
    cog = GCmd.GameVaultCog(types.SimpleNamespace())
    print("  subcommands:", sorted(c.name for c in GCmd.GameVaultCog.gamevault.commands))
    i = Interaction(admin=False); await cog.track.callback(cog, i, "Stoneshard"); print("  a member tries to track ->", i.log)
    state = tracking.load(); state["modes"] = {}; tracking.save(state)
    i = Interaction(); await cog.track.callback(cog, i, "Stoneshard"); print("  track ->", i.log[1][1], "|", tracking.load()["modes"])
    i = Interaction(); await cog.track.callback(cog, i, "hades"); print("  track by part of the name ->", i.log[1][1], "|", tracking.load()["modes"])
    i = Interaction(); await cog.track.callback(cog, i, "Nothing like it"); print("  track an unknown game ->", i.log[1][1])
    i = Interaction(); await cog.track.callback(cog, i, "moonstone"); await cog.untrack.callback(cog, i := Interaction(), "Final Fantasy XVI"); print("  untrack ->", i.log[1][1], "|", tracking.load()["modes"])
    i = Interaction(); print("  autocomplete 'sto' ->", [c.value for c in await cog.track_titles(i, "sto")], "| for a member:", await cog.track_titles(Interaction(admin=False), "sto"))
    i = Interaction(); await cog.tracking_list.callback(cog, i); print("  tracking ->", text(i.log[1][2]).replace(" / / ", " / ")[:620], "|", i.log[1][2].title)
    os.environ["GAMEVAULT_TRACK_USER"] = ""
    i = Interaction(); await cog.tracking_list.callback(cog, i); print("  tracking without a user ->", text(i.log[1][2])[:90])
    os.environ["GAMEVAULT_TRACK_USER"] = "alex"
    state = tracking.load(); state["modes"] = {}; tracking.save(state)
    FakeJackett.searched.clear()
    i = Interaction(); await cog.updates.callback(cog, i, "Final Fantasy XVI"); print("  updates for one game -> searched:", FakeJackett.searched, "|", text(i.log[1][2])[:330], "| buttons:", [x.label for x in i.log[1][3].children])
    print("  the game is a required option:", GCmd.GameVaultCog.updates.parameters[0].required, "| with suggestions:", GCmd.GameVaultCog.updates.parameters[0].autocomplete)
    FakeJackett.searched.clear()
    i = Interaction(); await cog.updates.callback(cog, i, "Hades II"); print("  one game, nothing newer ->", text(i.log[1][2]), "| view:", i.log[1][3])
    i = Interaction(admin=False); await cog.updates.callback(cog, i, "Hades II"); print("  a member ->", i.log)
    print("\n== a command that fails still answers ==")
    real_collect = UM.collect
    async def boom(keys=None, state=None): raise KeyError("x")
    UM.collect = boom
    i = Interaction(); await cog.updates.callback(cog, i, "Hades II"); print("  an unexpected error after deferring ->", i.log[0], "|", i.log[1][1])
    async def slow(keys=None, state=None): await asyncio.sleep(5)
    UM.collect = slow; GCmd.SEARCH_TIMEOUT = 0.1; shown = None
    i = Interaction(); await cog.updates.callback(cog, i, "Hades II"); print("  a search that never ends ->", i.log[1][1][:62])
    GCmd.SEARCH_TIMEOUT = 600; UM.collect = real_collect
    async def library_boom(self): raise ValueError("x")
    saved_library = GCmd.GameVaultCog._library; GCmd.GameVaultCog._library = library_boom
    i = Interaction(); await cog.track.callback(cog, i, "Hades II"); print("  track, error before any reply ->", i.log)
    GCmd.GameVaultCog._library = saved_library
    real_load = UM.load_tracked
    async def load_boom(state=None): raise RuntimeError("x")
    UM.load_tracked = load_boom
    i = Interaction(); await cog.tracking_list.callback(cog, i); print("  tracking, error ->", [l[1] for l in i.log if l[0] == "follow"])
    UM.load_tracked = real_load
    print("  the commands keep their options:", {c.name: [p.name for p in c.parameters] for c in GCmd.GameVaultCog.gamevault.commands if c.parameters})

    class FinishedQbt:
        async def get_torrents(self, category=None):
            return [{"name": "cairn1.1.638(95532)_win_gog", "hash": "ABC123", "category": "PC", "progress": 1.0, "completion_on": 5},
                    {"name": "Still.Going", "hash": "def456", "category": "PC", "progress": 0.4, "completion_on": 0}]
        async def close(self): pass
    GCmd.QBittorrentService = FinishedQbt
    import modules.gamevault.repackage_monitor as RMon
    os.environ.pop("GAMEVAULT_REPACKAGE_DIR", None)
    i = Interaction(); await cog.repackage.callback(cog, i, "Hades II", "abc123"); print("  repackage while off ->", i.log[0][1][:40])
    os.environ["GAMEVAULT_REPACKAGE_DIR"] = "/games/_updates"
    i = Interaction(admin=False); await cog.repackage.callback(cog, i, "Hades II", "abc123"); print("  repackage by a member ->", i.log)
    i = Interaction(); await cog.repackage.callback(cog, i, "Hades II", "def456"); print("  repackage of an unfinished download ->", i.log[1][1][:48])
    state = tracking.load(); state["offered"].append("abc123"); state["skipped"].append("abc123"); tracking.save(state)
    i = Interaction(); await cog.repackage.callback(cog, i, "Hades II", "ABC123"); print("  repackage ->", i.log[1][1][:70])
    state = tracking.load(); key = next(k for k, g in state["games"].items() if "abc123" in g.get("downloads", {}))
    print("  queued for the monitor:", state["games"][key]["title"], "|", sorted(state["games"][key]["downloads"]), "| offered again:", "abc123" not in state["offered"], "| no longer skipped:", "abc123" not in state["skipped"])
    print("  suggestions:", [c.name for c in await cog.repackage_torrents(Interaction(), "")], "| for a member:", await cog.repackage_torrents(Interaction(admin=False), ""))
    i = Interaction(); await cog.repackage.callback(cog, i, "Grand  Theft Auto VI", "abc123"); print("  repackage a new game ->", i.log[1][1][:62])
    state = tracking.load(); new_key = next(k for k, g in state["games"].items() if g.get("title") == "Grand Theft Auto VI"); gta = state["games"][new_key]
    print("  new game queued as:", gta["title"], "|", new_key, "|", sorted(gta["downloads"]), "| the other game keeps its title:", state["games"][key]["title"])
    import os as _os
    for auto in ("true", "false"):
        _os.environ["GAMEVAULT_REPACKAGE_AUTO"] = auto
        i = Interaction(); await cog.repackage.callback(cog, i, "Hades II", "abc123"); t = i.log[1][1]
        print("  reply with auto", auto, "->", "packing starts" in t, "| button" if "button" in t else "| no button", "| both:", "packing starts" in t and "button" in t)
    _os.environ.pop("GAMEVAULT_REPACKAGE_AUTO")
    saved_library = GCmd.GameVaultCog._library
    async def two_games(self): return {"hades ii": {"title": "Hades II", "files": []}, "hades iii": {"title": "Hades III", "files": []}}
    GCmd.GameVaultCog._library = two_games
    i = Interaction(); await cog.repackage.callback(cog, i, "hades", "abc123"); print("  a name that fits two games ->", i.log[1][1][:50])
    GCmd.GameVaultCog._library = saved_library
    i = Interaction(); await cog.repackage.callback(cog, i, "   ", "abc123"); print("  an empty title ->", i.log[1][1])
    print("  game suggestions: typed text first for a new game ->", [c.name for c in await cog.repackage_games(Interaction(), "Grand Theft")][:2], "| an existing game gets no extra entry ->", [c.name for c in await cog.repackage_games(Interaction(), "Hades II")])
    class TwoQbt:
        async def get_torrents(self, category=None):
            return [{"name": "cairn_1.1.638_(95532)_win_gog", "hash": "ABC123", "category": "PC", "progress": 1.0, "completion_on": 5},
                    {"name": "Grand Theft Auto VI (v1.0.2.1 Xbox Series Recompile, MULTi13) [FitGirl Repack]", "hash": "GTA666", "category": "PC", "progress": 1.0, "completion_on": 9}]
        async def close(self): pass
    GCmd.QBittorrentService = TwoQbt
    def asking(game):
        i = Interaction(); i.namespace = types.SimpleNamespace(game=game); return i
    names = lambda choices: [c.name[:22] for c in choices]
    print("  torrents, no game typed yet (newest first) ->", names(await cog.repackage_torrents(Interaction(), "")))
    print("  torrents for 'Grand Theft Auto VI (2026)' ->", names(await cog.repackage_torrents(asking("Grand Theft Auto VI (2026)"), "")))
    print("  torrents for 'cairn' ->", names(await cog.repackage_torrents(asking("cairn"), "")))
    print("  a title nothing resembles lists everything ->", names(await cog.repackage_torrents(asking("Something Else Entirely"), "")))
    i = Interaction(); await cog.repackage.callback(cog, i, "Hades II", "abc123"); print("  a title the download does not resemble ->", i.log[1][1][:80])
    i = Interaction(); await cog.repackage.callback(cog, i, "Cairn", "abc123"); print("  a title it does resemble ->", i.log[1][1][:60])
    os.environ.pop("GAMEVAULT_REPACKAGE_NEW_DIR", None)
    i = Interaction(); await cog.backlog.callback(cog, i); print("  backlog without the new-game folder ->", i.log[0][1][:40])
    os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"] = "/games/Windows"
    i = Interaction(admin=False); await cog.backlog.callback(cog, i); print("  backlog by a member ->", i.log[0][1])
    class ExtraQbt(TwoQbt):
        async def get_torrents(self, category=None):
            return await TwoQbt.get_torrents(self, category) + [{"name": "Some.Game.Update.v1.2-G", "hash": "UPD1", "category": "PC", "progress": 1.0, "completion_on": 11}, {"name": "Some Game Soundtrack", "hash": "OST1", "category": "PC", "progress": 1.0, "completion_on": 12}]
    GCmd.QBittorrentService = ExtraQbt
    i = Interaction(); await cog.backlog.callback(cog, i)
    shown = i.log[1]; view = shown[3]
    print("  backlog ->", shown[1].splitlines()[0], "|", [l[:40] for l in shown[1].splitlines()[1:-1]], "| button:", view.children[0].label)
    st = tracking.load(); st["skipped"] = ["gta666"]; tracking.save(st)
    pressed = Interaction(admin=False); pressed.response = types.SimpleNamespace(send_message=pressed._send, edit_message=pressed._send)
    await view.children[0].callback(pressed); print("  a member presses it ->", pressed.log[0][1], "| queued:", "gta666" in str(tracking.load()["games"]))
    pressed = Interaction(); pressed.response = types.SimpleNamespace(send_message=pressed._send, edit_message=pressed._send)
    await view.children[0].callback(pressed); st = tracking.load()
    gta = next(g for g in st["games"].values() if "gta666" in g.get("downloads", {}))["downloads"]["gta666"]
    print("  an administrator ->", pressed.log[0][1][:40], "| flags:", (gta["new"], gta["start"]), "| no longer skipped:", "gta666" not in st["skipped"])
    from datetime import datetime as DT
    os.environ["GAMEVAULT_REPACKAGE_WINDOW"] = "02:00-04:00"; RMon.now = lambda: DT(2026, 12, 10, 14, 0)
    os.environ["GAMEVAULT_REPACKAGE_AUTO"] = "true"
    ending = lambda i: i.log[1][1][i.log[1][1].index("is queued."):][:110]
    i = Interaction(); await cog.repackage.callback(cog, i, "Cairn", "abc123"); print("  window closed, AUTO on ->", ending(i))
    i = Interaction(); await cog.repackage.callback(cog, i, "Cairn", "abc123", now=True); print("  with now:true ->", ending(i))
    os.environ["GAMEVAULT_REPACKAGE_AUTO"] = "false"
    i = Interaction(); await cog.repackage.callback(cog, i, "Cairn", "abc123"); print("  window closed, AUTO off ->", ending(i))
    i = Interaction(); await cog.repackage.callback(cog, i, "Cairn", "abc123", now=True); print("  AUTO off with now:true ->", ending(i))
    i = Interaction(); await cog.backlog.callback(cog, i); view = i.log[1][3]
    print("  backlog, window closed -> buttons:", [b.label for b in view.children], "|", i.log[1][1].splitlines()[-1][-70:])
    pressed = Interaction(); pressed.response = types.SimpleNamespace(send_message=pressed._send, edit_message=pressed._send)
    await view.children[1].callback(pressed); st = tracking.load()
    print("  Pack now ->", pressed.log[0][1][-75:], "| flags:", sorted({(d["start"], d["now"]) for g in st["games"].values() for d in g.get("downloads", {}).values() if d.get("new")}))
    RMon.now = lambda: DT(2026, 12, 10, 3, 0)
    i = Interaction(); await cog.backlog.callback(cog, i)
    print("  backlog, window open -> buttons:", [b.label for b in i.log[1][3].children])
    import tempfile
    pcdir = Path(tempfile.mkdtemp())
    for n in ("Windows", "_updates", "Hades.II.v1.0-G", "Orphan.Game.v2.0-G", "Hades.Soundtrack-G", "Grand Theft Auto VI (v1.0.2.1 Xbox Series Recompile, MULTi13) [FitGirl Repack]"):
        (pcdir / n).mkdir()
    (pcdir / "Orphan.Game.v2.0-G" / "a.bin").write_bytes(b"x" * 2048)
    os.environ["GAMEVAULT_REPACKAGE_WINDOW"] = "02:00-04:00"; RMon.now = lambda: DT(2026, 12, 10, 14, 0)
    os.environ.pop("PC_GAMES_DIR", None)
    i = Interaction(); await cog.packing.callback(cog, i); print("  packing without PC_GAMES_DIR ->", i.log[0][1])
    os.environ["PC_GAMES_DIR"] = str(pcdir)
    i = Interaction(admin=False); await cog.packing.callback(cog, i); print("  packing by a member ->", i.log[0][1])
    i = Interaction(); await cog.packing.callback(cog, i); shown = i.log[1]
    print("  packing ->", shown[1].replace("\n", " / ")[:420]); print("  button while closed:", [b.label for b in shown[3].children], "| file:", i.files[-1])
    pressed = Interaction(); pressed.response = types.SimpleNamespace(send_message=pressed._send, edit_message=pressed._send)
    await shown[3].children[0].callback(pressed); print("  button ->", pressed.log[0][1][:70], "| window open now:", RMon.window_open())
    i = Interaction(); await cog.packing.callback(cog, i); print("  packing while overridden ->", i.log[1][1].splitlines()[0], "| button:", i.log[1][3])
    st = tracking.load(); st["pack_now"] = 0; tracking.save(st)
    for n in range(60): (pcdir / f"Many.Games.{n:02d}.v1.0-G").mkdir()
    i = Interaction(); await cog.packing.callback(cog, i); shown = i.log[1]
    print("  a long list ->", shown[1].replace("\n", " / ")[:80], "| attached:", i.files[-1].filename, "| lines in it:", i.files[-1].fp.read().decode().count("\n") > 60)
    os.environ.pop("PC_GAMES_DIR", None)
    for key in ("GAMEVAULT_REPACKAGE_WINDOW", "GAMEVAULT_REPACKAGE_AUTO"): os.environ.pop(key, None)
    RMon.now = lambda: DT.now()
    del os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"]
    GCmd.QBittorrentService = TwoQbt
    GCmd.QBittorrentService = FinishedQbt
    del os.environ["GAMEVAULT_REPACKAGE_DIR"]

    saved = os.environ.pop("JACKETT_API_KEY")
    i = Interaction(); await cog.updates.callback(cog, i, "Hades II"); print("  no Jackett ->", i.log)
    os.environ["JACKETT_API_KEY"] = saved


asyncio.run(main())
