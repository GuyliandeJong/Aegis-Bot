"""Repackaging a finished update for GameVault: the archive named after the file you have (version replaced, tags kept), the format following the library, zip, tar and 7z archives checked against the download, a size or space problem, nothing written outside the target folder, offers with a button (or none with AUTO), which downloads count as updates, GameVault listing the result before the download is removed, and every failure leaving the download alone."""
import asyncio
import logging
import os
import re
import sys
import tempfile
import types
from pathlib import Path

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("GAMEVAULT_", "JACKETT_", "PC_GAMES"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
os.environ.update(GAMEVAULT_URL="http://gamevault.example.test", GAMEVAULT_API_KEY="k")

from modules.gamevault import repackage as R, repackage_monitor as RM, tracking
import isolate  # state files go to a temporary folder

tracking.STATE_FILE = isolate.DATA / "gamevault_tracking.json"
WORK = Path(tempfile.mkdtemp(prefix="gv-repackage-", dir=str(isolate.DATA)))
GAMES_DIR = WORK / "games"
TARGET = GAMES_DIR / "_updates"
TARGET.mkdir(parents=True)
os.environ["PC_GAMES_DIR"] = str(GAMES_DIR)
os.environ["GAMEVAULT_REPACKAGE_DIR"] = str(TARGET)
RM.RepackageMonitor.LISTED_WAIT = 0
RM.RepackageMonitor.LISTED_TRIES = 2


def make_download(name, files):
    folder = GAMES_DIR / name
    for relative, size in files.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
    return folder


def torrent(name, digest, progress=1.0, added_on=2_000_000_000, category="PC"):
    return {"name": name, "hash": digest, "progress": progress, "added_on": added_on, "completion_on": 2_000_100_000, "category": category,
            "content_path": f"/qbt/PC/{name}", "size": 3000}


LIBRARY = [
    {"id": 1, "title": "Final Fantasy XVI", "file_path": "/files/Final Fantasy XVI (2023) (v1.0.0).zip", "created_at": "2026-11-24T10:00:00.000Z"},
    {"id": 2, "title": "Stoneshard", "file_path": "/files/Stoneshard (v0.9.1).zip", "created_at": "2026-11-24T10:00:00.000Z"},
]


NEWDIR = WORK / "windows"; NEWDIR.mkdir(exist_ok=True)


class FakeQbt:
    torrents = []
    deleted = []
    fail_delete = False
    async def get_torrents(self, category=None): return [t for t in FakeQbt.torrents if category in (None, t["category"])]
    async def get_storage_path(self, category): return "/qbt/PC"
    async def delete_torrent(self, torrent_hash, delete_files=False):
        if FakeQbt.fail_delete:
            raise RuntimeError("no")
        FakeQbt.deleted.append((torrent_hash, delete_files))
    async def close(self): pass


class FakeGV:
    configured = True
    reindexed = 0
    unreadable = False
    lists_new_files = True
    async def library(self):
        if FakeGV.unreadable:
            raise RM.GameVaultError("GameVault did not answer.")
        extra = [{"id": 900 + n, "title": re.sub(r"\s*\(v[^)]*\).*$", "", p.stem), "file_path": f"/files/_updates/{p.name}", "created_at": "2026-11-29T10:00:00.000Z"} for n, p in enumerate(sorted(TARGET.iterdir()))
                 if FakeGV.lists_new_files and not p.name.endswith(R.PARTIAL)]
        windows = [{"id": 950 + n, "title": p.stem, "file_path": f"/files/Windows/{p.parent.name}/{p.name}", "created_at": "2026-11-29T10:00:00.000Z"}
                   for n, p in enumerate(sorted(NEWDIR.rglob("*"))) if p.is_file() and FakeGV.lists_new_files and not p.name.endswith(R.PARTIAL)]
        return LIBRARY + extra + windows
    async def reindex(self):
        FakeGV.reindexed += 1; return (0, 0)


RM.QBittorrentService = FakeQbt; RM.GameVaultService = FakeGV


class Notes:
    def __init__(self): self.sent = []; self.bot = None
    def __getattr__(self, level):
        async def send(title, description="", **k):
            self.sent.append((level, title, description, k)); return types.SimpleNamespace(id=1, edit=_noop)
        return send


async def _noop(**k): pass


class Interaction:
    def __init__(self, admin=True):
        self.user = types.SimpleNamespace(guild_permissions=types.SimpleNamespace(administrator=admin))
        self.log = []
        self.response = types.SimpleNamespace(send_message=self._send)
    async def _send(self, content=None, **k): self.log.append(content)


def tree(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


async def settle(monitor):
    while RM._tasks:
        await asyncio.gather(*list(RM._tasks))


async def main():
    seven = R.find_7z() is not None
    print("== names ==")
    print("  the version is replaced, other tags stay:", R.new_name("Hades II (2024) (v1.0.0).7z", "Hades II", "v1.1.0", ".7z"))
    print("  a name with no version gets one:", R.new_name("Stoneshard.zip", "Stoneshard", "v2.0", ".zip"), "|", R.new_name("Game (EA) (2025).zip", "Game", "v3", ".zip"))
    print("  no file to follow:", R.new_name(None, "Final Fantasy XVI", "v1.2.0", ".7z"), "| a title that is not a file name:", R.new_name(None, "A/B: C*? <D>", "v1", ".zip"))
    import tempfile
    from pathlib import Path as P
    gog = P(tempfile.mkdtemp()); (gog / "DLC").mkdir(); (gog / "setup_game_1.0_(1).exe").write_bytes(b"x"); (gog / "setup_game_1.0_(1)-1.bin").write_bytes(b"x")
    nested = P(tempfile.mkdtemp()); (nested / "game_win_gog").mkdir(); (nested / "game_win_gog" / "setup_game.exe").write_bytes(b"x")
    portable = P(tempfile.mkdtemp()); (portable / "Game.exe").write_bytes(b"x")
    print("  installer sets:", R.installer_set(gog), R.installer_set(nested), "| a portable game, a single file:", R.installer_set(portable), R.installer_set(gog / "setup_game_1.0_(1).exe"))
    print("  an installer set is not tagged portable:", R.new_name("Cairn (v1.0.0) (W_P) (2026).7z", "Cairn", "v1.1.638", ".7z", True), "| a portable game keeps it:", R.new_name("Cairn (v1.0.0) (W_P) (2026).7z", "Cairn", "v1.1.638", ".7z", False))
    print("  new games are named like the library:", R.new_game_name("Grand Theft Auto VI (2026)", "v1.0.2.1", ".7z", True), "|", R.new_game_name("Balatro", "v1.0", ".7z", False), "| folders:", R.folder_name("Grand Theft Auto VI (2026)"), "|", R.folder_name("Castlevania: Belmont's Curse (2026)"))
    print("  a path in the old name is dropped:", R.new_name("../../etc/Game (v1).zip", "Game", "v2", ".zip"))
    print("  tags:", [R.version_tag(x) for x in ("v1.2.0", "build 20598772", "1.2", "Build_77")], "| from release names:", [RM.tag_for(n, 1_700_000_000) for n in ("Game.v2.1.3-G", "Game Build 5555-G", "Game-Group")])

    print("\n== the format ==")
    real = R.find_7z
    R.find_7z = lambda: "/usr/bin/7z"
    print("  most used wins:", R.pick_format(["a.7z", "b.7z", "c.zip"]), "| a tie prefers 7z:", R.pick_format(["a.7z", "b.zip"]), "| none known:", R.pick_format([]), "| only formats it cannot make:", R.pick_format(["a.rar", "b.iso"]))
    print("  the setting wins:", R.pick_format(["a.7z"], "zip"), R.pick_format(["a.zip"], ".TAR"))
    try: R.pick_format([], "rar")
    except R.RepackageError as ex: print("  an unknown setting ->", ex)
    R.find_7z = lambda: None
    print("  7z but no 7-Zip, auto falls back:", R.pick_format(["a.7z"]))
    try: R.pick_format(["a.zip"], "7z")
    except R.RepackageError as ex: print("  7z asked for without 7-Zip ->", ex)
    R.find_7z = real

    print("\n== archives ==")
    src = WORK / "Game Folder"
    (src / "sub").mkdir(parents=True); (src / "empty").mkdir()
    (src / "a.bin").write_bytes(b"a" * 1000); (src / "sub" / "b.dat").write_bytes(b"b" * 500)
    (src / "link").symlink_to(src / "a.bin")
    files, size = R.source_stats(src)
    print("  source: files", files, "bytes", size, "(a symlink and an empty folder are not counted)")
    for ext in (".zip", ".tar", ".7z"):
        target = WORK / f"out{ext}{R.PARTIAL}"
        if ext == ".7z" and not seven:
            print("  .7z archive: verified or skipped (no 7-Zip here):", True)
            continue
        R.build(src, target, compress=(ext == ".zip")); R.verify(target, files, size)
        print(f"  {ext} archive: verified, {files} file(s) and {size} bytes like the download (the symlink is left out)")
    try: R.verify(WORK / f"out.zip{R.PARTIAL}", files + 1, size)
    except R.RepackageError as ex: print("  a missing file is caught:", ex)
    try: R.verify(WORK / f"out.zip{R.PARTIAL}", files, size + 1)
    except R.RepackageError as ex: print("  a size that differs is caught:", ex)
    one = WORK / "disc.iso"; one.write_bytes(b"i" * 300)
    R.build(one, WORK / f"one.zip{R.PARTIAL}"); R.verify(WORK / f"one.zip{R.PARTIAL}", 1, 300); print("  one file instead of a folder: ok | stats:", R.source_stats(one))
    try: R.build(src, WORK / "x.rar")
    except R.RepackageError as ex: print("  a format it cannot make ->", ex)
    real_usage = R.shutil.disk_usage
    R.shutil.disk_usage = lambda folder: types.SimpleNamespace(free=2 * 1024 ** 3)
    R.check_space(WORK, 1024 ** 3 // 2); print("  space: enough")
    try: R.check_space(WORK, 5 * 1024 ** 3)
    except R.RepackageError as ex: print("  space: ->", ex)
    R.shutil.disk_usage = real_usage

    print("\n== where the download is ==")
    print("  below the save path:", RM.map_source("/qbt/PC/Game.v2-G", "/qbt/PC", "/games"), "| nested:", RM.map_source("/qbt/PC/Sub/Game.v2-G", "/qbt/PC", "/games"))
    print("  outside it, the last part:", RM.map_source("/elsewhere/Game.v2-G", "/qbt/PC", "/games"), "| no save path known:", RM.map_source("/qbt/PC/Game.v2-G", None, "/games"))

    print("\n== which downloads are offered ==")
    notes = Notes(); mon = RM.RepackageMonitor(notes)
    saved = os.environ.pop("GAMEVAULT_REPACKAGE_DIR")
    FakeQbt.torrents = [torrent("Final.Fantasy.XVI.v1.2.0-Group", "aaa")]
    await mon.check(); print("  no GAMEVAULT_REPACKAGE_DIR -> messages:", len(notes.sent), "| enabled:", mon.enabled())
    os.environ["GAMEVAULT_REPACKAGE_DIR"] = saved
    state = tracking.load()
    state["games"] = {"final fantasy 16": {"title": "Final Fantasy XVI", "announced_at": 2_000_000_000, "downloads": {"bbb": {"hash": "bbb", "title": "Final Fantasy XVI", "version": "v1.2.0"}}},
                      "stoneshard": {"title": "Stoneshard", "announced_at": 2_000_000_000}}
    tracking.save(state)
    FakeQbt.torrents = [
        torrent("Final.Fantasy.XVI.v1.2.0-Group", "aaa", added_on=2_000_000_500),          # after the announcement, matches a followed game
        torrent("Final.Fantasy.XVI.v1.1.0-Old", "old", added_on=1_000_000_000),              # long before it
        torrent("Stoneshard.v0.10.0", "ccc", progress=0.5, added_on=2_000_000_500),          # not finished
        torrent("Hades.II.v1.1.0", "ddd", added_on=2_000_000_500),                           # a game that is not followed
        torrent("Stoneshard.v0.10.0", "eee", added_on=2_000_000_500, category="Movies"),     # not a PC download
        torrent("Some.Recorded.Download", "bbb", added_on=1_000_000_000),                    # added by the bot for an update
    ]
    await mon.check()
    print("  offered:", [(n[3]["view"].job["hash"], n[3]["view"].job["tag"], n[3]["view"].job["title"]) for n in notes.sent], "| level:", {n[0] for n in notes.sent}, "| quiet hours do not hold it:", all(n[3]["exempt"] for n in notes.sent))
    print("  text:", notes.sent[0][2][:170].replace("\n", " / "))
    await mon.check(); print("  the next minute -> messages:", len(notes.sent), "(each is offered once)")

    print("\n== the button ==")
    view = notes.sent[0][3]["view"]; view.message = types.SimpleNamespace(edit=_noop)
    i = Interaction(admin=False); await view.children[0].callback(i); print("  a member:", i.log, "| running:", sorted(mon._running))
    make_download("Final.Fantasy.XVI.v1.2.0-Group", {"game.exe": 2000, "data/pak.bin": 1000})
    snapshot = tree(GAMES_DIR)
    FakeQbt.deleted.clear(); FakeGV.reindexed = 0
    i = Interaction(); await view.children[0].callback(i); await settle(mon)
    print("  an administrator:", i.log[0][:50], "| running afterwards:", sorted(mon._running))
    print("  written:", sorted(set(tree(GAMES_DIR)) - set(snapshot)), "| nothing else changed:", set(snapshot) <= set(tree(GAMES_DIR)))
    done = notes.sent[-1]
    print("  result:", done[0], "|", done[1], "|", done[2].replace("\n", " / ")[:230])
    print("  the torrent was removed with its files:", FakeQbt.deleted, "| re-index asked:", FakeGV.reindexed, "(asked right after packing)")
    print("  recorded:", {h: v["status"] for h, v in tracking.load()["repackaged"].items()}, "| the download folder is still there for qBittorrent to delete:", (GAMES_DIR / "Final.Fantasy.XVI.v1.2.0-Group").exists())

    print("\n== variations of the job ==")
    async def job(name, digest, key="stoneshard", title="Stoneshard", tag="v0.10.0", new=False, **env):
        for k, v in env.items():
            os.environ[k] = v
        make_download(name, {"Stoneshard.exe": 1500, "d.bin": 1500})
        n = Notes(); mon2 = RM.RepackageMonitor(n)
        FakeQbt.deleted.clear(); FakeGV.reindexed = 0
        await mon2.run_job({"hash": digest, "key": key, "title": title, "torrent": name, "tag": tag, "content_path": f"/qbt/PC/{name}", "size": 3000, "new": new})
        for k in env:
            os.environ.pop(k, None)
        return n
    n = await job("Stoneshard.v0.10.0-G", "s1")
    print("  the name follows the file in GameVault:", sorted(p.name for p in TARGET.iterdir() if "Stoneshard" in p.name), "|", n.sent[-1][1])
    n = await job("Brand.New.Game.v1.0.2-G", "s20", key="brand new game 1", title="Brand New Game: Deluxe", tag="v1.0.2", new=True)
    print("  a game that is not in GameVault is named from its title:", sorted(p.name for p in TARGET.iterdir() if "Brand" in p.name), "|", n.sent[-1][0])
    n = await job("Stoneshard.v0.11.0-G", "s2", tag="v0.11.0", GAMEVAULT_REPACKAGE_DELETE_SOURCE="false")
    print("  delete switched off:", n.sent[-1][1], "| deleted:", FakeQbt.deleted, "|", n.sent[-1][2].splitlines()[-1])
    FakeGV.lists_new_files = False
    n = await job("Stoneshard.v0.12.0-G", "s3", tag="v0.12.0")
    print("  GameVault never lists it:", n.sent[-1][0], n.sent[-1][1], "| deleted:", FakeQbt.deleted, "| re-index asked once:", FakeGV.reindexed, "| archive kept:", (TARGET / "Stoneshard (v0.12.0).zip").exists())
    FakeGV.lists_new_files = True
    FakeQbt.fail_delete = True
    n = await job("Stoneshard.v0.13.0-G", "s4", tag="v0.13.0")
    print("  qBittorrent cannot remove it:", n.sent[-1][1], "|", n.sent[-1][2].splitlines()[-1])
    FakeQbt.fail_delete = False
    n = await job("Stoneshard.v0.10.0-G", "s5")
    print("  the archive already exists:", n.sent[-1][1], "|", n.sent[-1][2].splitlines()[0][:80], "| button:", type(n.sent[-1][3]["view"]).__name__, n.sent[-1][3]["view"].children[0].label)
    FakeGV.unreadable = True
    n = await job("Stoneshard.v0.14.0-G", "s6", tag="v0.14.0")
    print("  GameVault cannot be read:", n.sent[-1][1], "|", n.sent[-1][2].splitlines()[0])
    FakeGV.unreadable = False
    n = Notes(); mon2 = RM.RepackageMonitor(n)
    await mon2.run_job({"hash": "s7", "key": "stoneshard", "title": "Stoneshard", "torrent": "Gone", "tag": "v1", "content_path": "/qbt/PC/Gone", "size": 1})
    print("  the download is not where expected:", n.sent[-1][1], "|", n.sent[-1][2].splitlines()[0].replace(str(GAMES_DIR), "<games>")[:90])
    n = Notes(); mon2 = RM.RepackageMonitor(n)
    (WORK / "outside").mkdir(exist_ok=True); (WORK / "outside" / "secret.txt").write_text("secret")
    await mon2.run_job({"hash": "s11", "key": "stoneshard", "title": "Stoneshard", "torrent": "x", "tag": "v1", "content_path": "/qbt/PC/../../outside", "size": 6})
    print("  a content path that climbs out of the games folder:", n.sent[-1][2].splitlines()[0], "| nothing packed:", [p.name for p in TARGET.iterdir() if "outside" in p.name.lower()])
    make_download("Empty.v1", {})
    (GAMES_DIR / "Empty.v1").mkdir(exist_ok=True)
    await mon2.run_job({"hash": "s8", "key": "stoneshard", "title": "Stoneshard", "torrent": "Empty.v1", "tag": "v1", "content_path": "/qbt/PC/Empty.v1", "size": 0})
    print("  nothing in the download:", n.sent[-1][2].splitlines()[0])
    R.shutil.disk_usage = lambda folder: types.SimpleNamespace(free=10)
    n = await job("Stoneshard.v0.15.0-G", "s9", tag="v0.15.0")
    R.shutil.disk_usage = real_usage
    print("  no space:", n.sent[-1][1], "|", n.sent[-1][2].splitlines()[0][:60], "| nothing written:", [p.name for p in TARGET.iterdir() if "0.15" in p.name])
    os.environ["PC_GAMES_DIR"] = ""
    n = Notes(); await RM.RepackageMonitor(n).run_job({"hash": "s10", "key": "stoneshard", "title": "Stoneshard", "torrent": "x", "tag": "v1", "content_path": "/x", "size": 1})
    print("  PC_GAMES_DIR missing:", n.sent[-1][2].splitlines()[0]); os.environ["PC_GAMES_DIR"] = str(GAMES_DIR)
    print("  no partial files left behind:", [p.name for p in TARGET.iterdir() if p.name.endswith(R.PARTIAL)])
    print("  the target folder holds only archives:", sorted({p.suffix for p in TARGET.iterdir()}))

    print("\n== AUTO: no button ==")
    os.environ["GAMEVAULT_REPACKAGE_AUTO"] = "true"
    state = tracking.load(); state["offered"] = []; state["repackaged"] = {}; tracking.save(state)
    make_download("Final.Fantasy.XVI.v1.3.0-Group", {"game.exe": 2000})
    FakeQbt.torrents = [torrent("Final.Fantasy.XVI.v1.3.0-Group", "auto1", added_on=2_000_000_500)]
    notes = Notes(); mon = RM.RepackageMonitor(notes); FakeQbt.deleted.clear()
    await mon.check(); await settle(mon)
    print("  messages:", [(n[0], n[1]) for n in notes.sent], "| removed:", FakeQbt.deleted, "| archive:", sorted(p.name for p in TARGET.iterdir() if "Fantasy" in p.name))
    await mon.check(); await settle(mon); print("  the next minute -> messages:", len(notes.sent))
    os.environ.pop("GAMEVAULT_REPACKAGE_AUTO")

    print("\n== new games ==")
    os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"] = str(NEWDIR)
    state = tracking.load(); state["offered"] = []; state["repackaged"] = {}; state["new_since"] = 0; state["skipped"] = []; state["games"] = {}; tracking.save(state)
    old = torrent("Already.There.v1.0-G", "n0"); old["completion_on"] = 1_000
    make_download("Already.There.v1.0-G", {"a.exe": 100})
    FakeQbt.torrents = [old]
    notes = Notes(); mon = RM.RepackageMonitor(notes)
    await mon.check(); print("  switched on: downloads that are already finished are not touched ->", len(notes.sent), "| from now on:", tracking.load()["new_since"] > 0)
    since = tracking.load()["new_since"]
    fresh = torrent("Brand.New.Game.v1.0.2-G", "n1"); fresh["completion_on"] = since + 10
    known = torrent("Stoneshard.v0.20.0-G", "n2"); known["completion_on"] = since + 10
    make_download("Brand.New.Game.v1.0.2-G", {"setup_brand.exe": 2000, "data.bin": 1000})
    FakeQbt.torrents = [old, fresh, known]
    await mon.check()
    print("  offered:", [(n[1], n[3]["view"].job["title"], n[3]["view"].job["tag"], n[3]["view"].job["new"]) for n in notes.sent], "| the game GameVault has is left alone:", "n2" in tracking.load()["skipped"])
    print("  text:", notes.sent[0][2][:150].replace("\n", " / "))
    await mon.check(); print("  the next minute -> messages:", len(notes.sent))
    os.environ["GAMEVAULT_REPACKAGE_AUTO"] = "true"
    state = tracking.load(); state["offered"] = []; tracking.save(state)
    notes = Notes(); mon = RM.RepackageMonitor(notes); FakeQbt.deleted.clear(); FakeGV.reindexed = 0
    await mon.check(); await settle(mon)
    print("  AUTO ->", [(n[0], n[1]) for n in notes.sent], "| in its own folder:", sorted(str(p.relative_to(NEWDIR)) for p in NEWDIR.rglob("*") if p.is_file()))
    print("  GameVault asked to re-index:", FakeGV.reindexed, "| removed:", FakeQbt.deleted, "|", notes.sent[-1][2].splitlines()[0][:90])
    os.environ.pop("GAMEVAULT_REPACKAGE_AUTO"); os.environ.pop("GAMEVAULT_REPACKAGE_NEW_DIR")

    print("\n== the progress message ==")
    from modules.gamevault import repackage as RP
    for done, total, secs in ((0, 1000, 0), (250, 1000, 10), (1000, 1000, 10), (5, 0, 10)):
        print("  ", done, total, "->", RP.progress_text(done, total, secs).replace("\n", " / "))
    class Msg:
        _ids = iter(range(900, 999))
        def __init__(self, embed):
            self.embeds = [embed]; self.edits = []; self.deleted = False
            self.id = next(Msg._ids); self.channel = types.SimpleNamespace(id=55)
        async def edit(self, embed=None): self.edits.append(embed.description.split("\n")[1])
        async def delete(self): self.deleted = True
    class Post:
        bot = None
        def __init__(self): self.msg = None
        async def info(self, title, description="", **k):
            self.msg = Msg(types.SimpleNamespace(description=description)); self.title = title; return self.msg
    post = Post(); mon4 = RM.RepackageMonitor(post); mon4.PROGRESS_FIRST = 0; mon4.PROGRESS_EVERY = 0.02
    part = GAMES_DIR / "grow.partial"; part.write_bytes(b"x" * 400)
    task = asyncio.create_task(mon4._progress({"title": "Big Game"}, part, 1000)); await asyncio.sleep(0.05)
    part.write_bytes(b"x" * 900); await asyncio.sleep(0.06)
    import utils.open_messages as OM
    print("  recorded for a restart:", str(post.msg.id) in OM._load(), "| note starts:", OM._load()[str(post.msg.id)]["note"][:48])
    await mon4._stop_progress(task, "Checking the archive")
    print("  posted:", post.title, "| edited while packing:", len(post.msg.edits) > 1, "| last line:", post.msg.embeds[0].description.splitlines()[-1], "| deleted yet:", post.msg.deleted)
    await mon4._stop_progress(asyncio.create_task(asyncio.sleep(0)))
    print("  at the end:", "deleted" if post.msg.deleted else "kept")
    print("  no longer recorded once it is deleted:", str(post.msg.id) not in OM._load())
    again = Post(); mon6 = RM.RepackageMonitor(again); mon6.PROGRESS_FIRST = 0; mon6.PROGRESS_EVERY = 0.02
    task = asyncio.create_task(mon6._progress({"title": "Cut Off", "hash": "h9"}, part if part.exists() else GAMES_DIR / "x.partial", 1000)); await asyncio.sleep(0.05)
    task.cancel()
    edited = []
    class Partial:
        async def edit(self, content=None, view=None): edited.append((content[:30], view))
    class Channel:
        def get_partial_message(self, mid): return Partial()
    await OM.expire_all(types.SimpleNamespace(get_channel=lambda cid: Channel()))
    print("  after a restart the message says:", edited, "| records left:", str(again.msg.id) in OM._load())
    part.unlink()
    quick = Post(); mon5 = RM.RepackageMonitor(quick); mon5.PROGRESS_FIRST = 5
    t = asyncio.create_task(mon5._progress({"title": "Small"}, part, 10)); await asyncio.sleep(0.02); await mon5._stop_progress(t)
    print("  a quick pack posts nothing:", quick.msg is None)

    print("\n== a job that crashes ==")
    async def boom(job): raise RuntimeError("x")
    n = Notes(); mon3 = RM.RepackageMonitor(n); mon3.run_job = boom
    mon3.start({"hash": "crash", "key": "k", "title": "Crash", "torrent": "t", "tag": "v1", "content_path": "", "size": 0}); await settle(mon3)
    print("  ->", n.sent[-1][1], "|", n.sent[-1][2].splitlines()[0], "| running:", sorted(mon3._running))

    print("\n== backlog ==")
    os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"] = str(NEWDIR)
    make_download("Backlog.Game.v1.0-G", {"game.exe": 2000})
    FakeQbt.torrents = [torrent("Backlog.Game.v1.0-G", "bl1")]
    state = tracking.load(); state["offered"] = []; state["repackaged"] = {}; state["skipped"] = []; state["games"] = {}
    tracking.mark_downloaded(state, "backlog game", {"hash": "bl1", "name": "Backlog.Game.v1.0-G", "manual": True, "new": True, "start": True}); state["games"]["backlog game"]["title"] = "Backlog Game"; tracking.save(state)
    notes = Notes(); mon = RM.RepackageMonitor(notes); FakeQbt.deleted.clear()
    await mon.check(); await settle(mon)
    print("  queued by the command, AUTO off ->", [(n[0], n[1]) for n in notes.sent], "| no button asked for:", not any("view" in n[3] for n in notes.sent), "| folder:", sorted(str(p.relative_to(NEWDIR)) for p in NEWDIR.rglob("*") if p.is_file() and "Backlog" in p.name))
    os.environ.pop("GAMEVAULT_REPACKAGE_NEW_DIR")

    print("\n== what is left in the PC folder ==")
    pc = WORK / "pcfolder"; pc.mkdir(exist_ok=True)
    for n in ("Windows", "Linux", "_updates", ".backup", "Final.Fantasy.XVI.v1.2.0-Group", "Orphan.Game.v2.0-G", "Torrent.Game.v1.0-G", "Loading.Game.v1.0-G", "Hades.Soundtrack-G"):
        (pc / n).mkdir(exist_ok=True)
    (pc / "Loose.Game.v1.0.zip").write_bytes(b"x" * 10)
    found = R.scan_pc_folder(str(pc), ["Final Fantasy XVI", "Stoneshard"], [
        {"name": "Torrent.Game.v1.0-G", "hash": "AA11", "progress": 1.0, "content_path": "/qbt/PC/Torrent.Game.v1.0-G"},
        {"name": "Loading.Game.v1.0-G", "hash": "BB22", "progress": 0.4, "content_path": "/qbt/PC/Loading.Game.v1.0-G"},
    ])
    print("  entries:", [(e["name"], e["title"], e["extra"], e["hash"], e["done"]) for e in found])
    print("  missing folder ->", R.scan_pc_folder(str(pc / "nope"), [], []))

    print("\n== metadata of new games ==")
    good = {"metadata": {"title": "Brand New Game", "cover": {"id": 1}}, "provider_metadata": [{"provider_slug": "igdb"}]}
    cases = {
        "answer without metadata fields": {},
        "metadata is null": {"metadata": None},
        "all fine": good,
        "no provider yet": {**good, "provider_metadata": []},
        "no cover and another title": {"metadata": {"title": "Something Else", "cover": None}, "provider_metadata": [{}]},
        "cover not reported": {"metadata": {"title": "Brand New Game"}},
    }
    for label, raw in cases.items():
        print("  ", label, "->", R.metadata_problems("Brand New Game", raw))
    class MetaGV(FakeGV):
        games = []
        async def library(self): return list(MetaGV.games)
    RM.GameVaultService = MetaGV
    def listed(raw): return {"id": 1, "title": "x", "file_path": "/files/Windows/Brand New Game/Brand New Game (v1.0.2) (W_S).7z", **raw}
    async def looked(raw, since_ago=600, give_up=1800, library=True):
        MetaGV.games = [listed(raw)] if library else []
        st = tracking.load(); st["meta"] = [{"archive": "Brand New Game (v1.0.2) (W_S).7z", "title": "Brand New Game", "since": int(__import__("time").time()) - since_ago}]; tracking.save(st)
        n = Notes(); mm = RM.RepackageMonitor(n); mm.META_GIVE_UP = give_up
        await mm._check_metadata()
        return n, mm
    n, _ = await looked(good); print("  fine ->", len(n.sent), "alert(s) | still watched:", len(tracking.load()["meta"]))
    n, _ = await looked({"metadata": {"title": "Something Else", "cover": None}, "provider_metadata": [{}]})
    print("  wrong match ->", [(a[0], a[1]) for a in n.sent], "|", n.sent[0][2].replace("\n", " / ")[:150], "| still watched:", len(tracking.load()["meta"]))
    n, _ = await looked({**good, "provider_metadata": []}, since_ago=600)
    print("  no provider yet, ten minutes -> alerts:", len(n.sent), "| still watched:", len(tracking.load()["meta"]))
    n, _ = await looked({**good, "provider_metadata": []}, since_ago=2000)
    print("  no provider after 33 minutes ->", n.sent[0][2].replace("\n", " / ")[:110], "| still watched:", len(tracking.load()["meta"]))
    n, _ = await looked(good, since_ago=100); print("  too early -> alerts:", len(n.sent), "| still watched:", len(tracking.load()["meta"]))
    n, _ = await looked(good, since_ago=600, library=False); print("  not listed (yet) -> alerts:", len(n.sent), "| still watched:", len(tracking.load()["meta"]))
    n, _ = await looked(good, since_ago=4000, library=False); print("  gone for over an hour -> still watched:", len(tracking.load()["meta"]))
    RM.GameVaultService = FakeGV
    os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"] = str(NEWDIR)
    n = await job("Meta.Game.v1.0-G", "m1", key="meta game", title="Meta Game", tag="v1.0", new=True)
    mark = [m["title"] for m in tracking.load()["meta"]]
    n = await job("Final.Fantasy.XVI.v1.9.0-G", "m2", key="final fantasy xvi", title="Final Fantasy XVI", tag="v1.9.0")
    print("  a packed new game is watched, an update is not ->", mark, [m["title"] for m in tracking.load()["meta"]])
    os.environ.pop("GAMEVAULT_REPACKAGE_NEW_DIR")

    print("\n== the packing window ==")
    from datetime import datetime as DT
    os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"] = str(NEWDIR)
    os.environ["GAMEVAULT_REPACKAGE_WINDOW"] = "02:00-04:00"
    def queue(name, digest, key, **flags):
        make_download(name, {"game.exe": 2000})
        FakeQbt.torrents = [torrent(name, digest)]
        st = tracking.load(); st["offered"] = []; st["repackaged"] = {}; st["skipped"] = []; st["games"] = {}; st["pack_now"] = 0
        tracking.mark_downloaded(st, key, {"hash": digest, "name": name, "manual": True, "new": True, "start": True, **flags}); st["games"][key]["title"] = key.title(); tracking.save(st)
    def made(word): return sorted(p.name for p in NEWDIR.rglob("*") if p.is_file() and word in p.name)
    RM.now = lambda: DT(2026, 12, 10, 14, 0)
    print("  window", RM.window(), "| at 14:00 open:", RM.window_open(), "| at 02:30 open:", (setattr(RM, "now", lambda: DT(2026, 12, 10, 2, 30)) or RM.window_open()), "| at 04:00 open:", (setattr(RM, "now", lambda: DT(2026, 12, 10, 4, 0)) or RM.window_open()))
    RM.now = lambda: DT(2026, 12, 10, 14, 0)
    queue("Window.Game.One.v1.0-G", "w1", "window game one")
    notes = Notes(); mon = RM.RepackageMonitor(notes); await mon.check(); await settle(mon)
    print("  14:00, queued job -> messages:", len(notes.sent), "| archives:", made("Window Game One"), "| started:", "w1" in tracking.load()["offered"])
    RM.now = lambda: DT(2026, 12, 10, 2, 30)
    await mon.check(); await settle(mon)
    print("  02:30 -> messages:", [n[1] for n in notes.sent], "| archives:", len(made("Window Game One")))
    RM.now = lambda: DT(2026, 12, 10, 14, 0)
    queue("Window.Game.Two.v1.0-G", "w2", "window game two", now=True)
    notes = Notes(); mon = RM.RepackageMonitor(notes); await mon.check(); await settle(mon)
    print("  14:00, queued with now -> messages:", [n[1] for n in notes.sent], "| archives:", len(made("Window Game Two")))
    queue("Window.Game.Three.v1.0-G", "w3", "window game three")
    st = tracking.load(); st["pack_now"] = int(__import__("time").time()); tracking.save(st)
    notes = Notes(); mon = RM.RepackageMonitor(notes); await mon.check(); await settle(mon)
    print("  14:00, overridden for a while -> messages:", [n[1] for n in notes.sent], "| archives:", len(made("Window Game Three")))
    st = tracking.load(); st["pack_now"] = int(__import__("time").time()) - 7 * 3600; tracking.save(st)
    print("  the override ends after", RM.OVERRIDE_HOURS, "hours -> open at 14:00:", RM.window_open())
    queue("Window.Game.Four.v1.0-G", "w4", "window game four")
    st = tracking.load(); st["offered"] = ["w4"]; tracking.save(st)
    notes = Notes(); mon = RM.RepackageMonitor(notes)
    mon.start({"hash": "w4", "key": "window game four", "title": "Window Game Four", "torrent": "Window.Game.Four.v1.0-G", "tag": "v1.0", "content_path": "/qbt/PC/Window.Game.Four.v1.0-G", "size": 1, "new": True}); await settle(mon)
    print("  a job that waited in the queue past the closing time -> messages:", len(notes.sent), "| archives:", len(made("Window Game Four")), "| offered again later:", "w4" not in tracking.load()["offered"])
    os.environ["GAMEVAULT_REPACKAGE_WINDOW"] = "soon"; RM._window_warned = False
    print("  not a window -> any time:", RM.window(), RM.window_open())
    os.environ.pop("GAMEVAULT_REPACKAGE_WINDOW"); os.environ.pop("GAMEVAULT_REPACKAGE_NEW_DIR"); RM.now = lambda: DT.now()

    print("\n== releases that are not games ==")
    for n in ("Hades II", "Cyberpunk 2077 (v2.1 + 3 DLCs)", "Game.Update.v1.0.3-GROUP", "Game Name - Update Only", "Elden Ring Soundtrack", "Game Crack Only", "Update Fighters v1.0", "Patchwork Heroes"):
        print("  ", n, "->", R.is_extra(n))
    os.environ["GAMEVAULT_REPACKAGE_NEW_DIR"] = str(NEWDIR)
    state = tracking.load(); state["offered"] = []; state["repackaged"] = {}; state["skipped"] = []; state["games"] = {}; state["new_since"] = 1; tracking.save(state)
    extra = torrent("Brand.Extra.Game.Update.v1.0.3-G", "ex1"); extra["completion_on"] = 2_000_000_000
    make_download("Brand.Extra.Game.Update.v1.0.3-G", {"update.exe": 100})
    FakeQbt.torrents = [extra]
    notes = Notes(); mon = RM.RepackageMonitor(notes)
    await mon.check(); await settle(mon)
    print("  an update-only release is not packed as a new game:", len(notes.sent), "message(s) | passed over:", "ex1" in tracking.load()["skipped"])
    os.environ.pop("GAMEVAULT_REPACKAGE_NEW_DIR")

    print("\n== older versions ==")
    for new, names in (
        ("Cairn (v1.1.638) (W_S) (2026).zip", ["Cairn (v1.0.0) (W_P) (2026).7z", "Cairn (v1.1.638) (W_S) (2026).zip", "setup_cairn_1.1.638.exe", "Cairn (v2.0.0).7z", "Cairn.7z"]),
        ("Game (build 5000).7z", ["Game (build 4000).7z", "Game (v1.2).7z", "Game (build 6000).7z"]),
        ("Game (v1.5).7z", ["Game (v1.4.2).7z", "Game (v1.4).7z", "Game (2026.01.02).7z"]),
        ("Game (v1.0.0).7z", ["Game (v0.9.0).7z"]),
    ):
        print("  ", new, "->", R.older_versions(names, new))
    state = tracking.load(); state["offered"] = []; state["repackaged"] = {}; tracking.save(state)
    before = sorted(p.name for p in TARGET.iterdir() if "Stoneshard" in p.name)
    n = await job("Stoneshard.v0.29.0-G", "s30", tag="v0.29.0")
    print("  switched off: nothing removed:", [x for x in before if not (TARGET / x).exists()], "|", n.sent[-1][2].count("older version"))
    n = await job("Stoneshard.v0.29.5-G", "s30b", tag="v0.29.5", GAMEVAULT_REPACKAGE_DELETE_OLD="dry")
    print("  dry run: files deleted:", [x for x in before if not (TARGET / x).exists()], "| lines:", [l[:38] for l in n.sent[-1][2].splitlines() if "Would remove" in l][:2], "| re-index asked:", FakeGV.reindexed)
    n = await job("Stoneshard.v0.30.0-G", "s31", tag="v0.30.0", GAMEVAULT_REPACKAGE_DELETE_OLD="true")
    left = sorted(p.name for p in TARGET.iterdir() if "Stoneshard" in p.name)
    print("  switched on: left in the folder:", left, "| re-index asked:", FakeGV.reindexed)
    print("  ", [l for l in n.sent[-1][2].splitlines() if "older version" in l][:2], "| lines:", n.sent[-1][2].count("older version"))


asyncio.run(main())
