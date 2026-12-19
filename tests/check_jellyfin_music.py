"""Music in Jellyfin: matching typed or torrent text to albums, the 'already available' embed, and "Now in Jellyfin" after an album downloads."""
import asyncio
import logging
import os
import sys
import types

import stubs
from stubs import HTTP

os.environ.update({"JELLYFIN_1_URL": "http://home:8096", "JELLYFIN_1_API_KEY": "k1", "JELLYFIN_1_NAME": "Home"})
os.environ["SUBTITLE_AUTO_DOWNLOAD"] = "false"

ALBUMS = [
    {"Id": "a1", "Name": "Movements", "AlbumArtist": "Solar Fields", "ProductionYear": 2005, "Type": "MusicAlbum"},
    {"Id": "a2", "Name": "Weezer", "AlbumArtist": "Weezer", "ProductionYear": 1994, "Type": "MusicAlbum"},
    {"Id": "a3", "Name": "1989", "AlbumArtist": "Taylor Swift", "ProductionYear": 2014, "Type": "MusicAlbum"},
    {"Id": "a4", "Name": "Mirrors Edge", "AlbumArtist": "Solar Fields", "ProductionYear": 2008, "Type": "MusicAlbum",
     "AlbumArtists": [{"Name": "Solar Fields"}, {"Name": "Faith No More"}]},
    {"Id": "a5", "Name": "Hits", "AlbumArtist": "Various Artists", "Type": "MusicAlbum"},
    {"Id": "a7", "Name": "Dive", "AlbumArtist": "Tycho", "ProductionYear": 2011, "Type": "MusicAlbum"},
    {"Id": "a8", "Name": "Awake", "AlbumArtist": "Tycho", "ProductionYear": 2014, "Type": "MusicAlbum",
     "Path": "/music/Tycho - Awake (2014) [FLAC 24-96]"},
    {"Id": "a9", "Name": "Movements II", "AlbumArtist": "Solar Fields", "Type": "MusicAlbum"},
]
SEEN = {"requests": [], "refresh": 0, "listed": 0}
LATE = {"Id": "a6", "Name": "Earthshine", "AlbumArtist": "Solar Fields", "ProductionYear": 2012, "Type": "MusicAlbum"}


def script(method, url, kw):
    if url.endswith("/Library/Refresh"):
        SEEN["refresh"] += 1
        return 204, None
    params = kw["params"]
    SEEN["requests"].append((params.get("IncludeItemTypes"), params.get("SearchTerm")))
    if params.get("IncludeItemTypes") != "MusicAlbum":
        return 200, {"Items": []}
    SEEN["listed"] += 1
    # The new album is only listed from the third request on, as if the scan took a while.
    return 200, {"Items": ALBUMS + ([LATE] if SEEN["listed"] >= 3 else [])}


HTTP.script = script
from modules.jellyfin import library_followup as LF
from modules.jellyfin import music_library as ML
from modules.jellyfin.jellyfin_service import JellyfinService as J
from modules.torrents import torrent_requesters as TR
import modules.torrents.torrent.search as SM
import isolate  # state files go to a temporary folder

LF.CHECK_INTERVAL = 0.01
LF.CHECKS = 4
LF.REFRESH_AGAIN_AFTER = 2

print("== matching text to an album ==")
CASES = [
    ("Solar Fields Movements", 0), ("solar fields - movements", 0), ("Solar Fields Movements 2", 0), ("Solar Fields Movements II", 0),
    ("Solar.Fields.-.Movements.2005.FLAC-GRP", 0), ("Solar Fields - Movements (2005) [FLAC 16-44.1 CD] RIP", 0),
    ("Movements", 0), ("Solar Fields", 0), ("Solar Fields Earthshine", 0),
    ("Weezer Weezer", 1), ("Weezer Pinkerton", 1), ("Taylor Swift 1989", 2), ("Taylor Swift 1989 Taylor's Version", 2),
    ("Taylor Swift 1989 (Taylor's Version)", 2),
    ("Solar Fields Mirror's Edge", 3), ("Faith No More Mirrors Edge", 3), ("Various Artists Hits", 4),
    ("Tycho - Dive (2011) [FLAC 24-96] WEB-GRP", 5), ("Tycho.Dive.2011.FLAC-GRP", 5), ("Solar Fields - Movements (2005) FLAC GRP", 0),
    ("Tycho - Awake (2014) [FLAC 24-96]", 6), ("Awake", 6),
]
for text, index in CASES:
    print(f"  {text!r:56} vs {ALBUMS[index]['Name']!r:12} -> {ML.matches(text, ALBUMS[index])}")
STANDARD = {"Name": "AfterLife", "AlbumArtist": "Five Finger Death Punch", "Type": "MusicAlbum"}
DELUXE = {"Name": "AfterLife (Deluxe)", "AlbumArtist": "Five Finger Death Punch", "Type": "MusicAlbum"}
PLAIN = "Five Finger Death Punch AfterLife (2022) [24Bit 48kHz] FLAC [PMEDIA]"
BIGGER = "Five Finger Death Punch AfterLife (Deluxe) (2024) [24Bit 48kHz] FLAC [PMEDIA]"
print("  editions: plain vs standard", ML.matches(PLAIN, STANDARD), "| plain vs deluxe", ML.matches(PLAIN, DELUXE),
      "| deluxe vs standard", ML.matches(BIGGER, STANDARD), "| deluxe vs deluxe", ML.matches(BIGGER, DELUXE),
      "| best of both:", ML.best(BIGGER, [STANDARD, DELUXE])["Name"], "|", ML.best(PLAIN, [DELUXE, STANDARD])["Name"])
print("  label:", ML.label(ALBUMS[0]), "|", ML.label({"Name": "Loose"}))
print("  best of two:", ML.best("Solar Fields Movements II", [ALBUMS[0], ALBUMS[7]])["Name"], "|", ML.best("Solar Fields Movements", [ALBUMS[7], ALBUMS[0]])["Name"], "|", ML.best("Nothing", ALBUMS))


async def find(text, category="Music"):
    return await J().find_matches(text, category)


print("\n== lookup on the server ==")
for text in ("Solar Fields Movements", "solar fields", "Weezer Pinkerton", "Taylor Swift 1989"):
    found = asyncio.run(find(text))
    print(f"  {text!r:26} -> {[(m['server'], m['title'], m['year'], m['type']) for m in found]}")
SEEN["listed"] = 0
print("  lower-case category   ->", [m["title"] for m in asyncio.run(find("Solar Fields Movements", "music"))])
print("  one listing per search, no search term sent:", {t for t in SEEN["requests"] if t[0] == "MusicAlbum"})
SEEN["listed"] = 0

print("\n== the search check ==")
cog = SM.TorrentSearchMixin()
hit = asyncio.run(SM.TorrentSearchMixin._check_jellyfin(cog, "Solar Fields Movements", "Music"))
print("  album owned    ->", [m["title"] for m in hit])
print("  not owned      ->", asyncio.run(SM.TorrentSearchMixin._check_jellyfin(cog, "Solar Fields Earthshine", "Music")))
print("  Games skipped  ->", asyncio.run(SM.TorrentSearchMixin._check_jellyfin(cog, "Solar Fields Movements", "PC")))
embed = cog._build_jellyfin_embed(hit)
print(f"\n[{embed.title}]\n{embed.description}")
source = SM.TorrentSearchMixin._jellyfin_download_source(hit, "Music")
print("copy offered from another server:", source)


class Notes:
    def __init__(self): self.sent = []
    async def success(self, title, description, **k): self.sent.append((title, description, k.get("content")))


async def follow(name, hash_):
    notes = Notes()
    await LF.follow_up(notes, {"name": name, "category": "Music", "hash": hash_})
    return notes.sent


print("\n== after an album downloads ==")
TR.remember("h1", 222)
SEEN["listed"] = 0; SEEN["refresh"] = 0
# A machine that booted seconds ago: the first refresh must still happen.
LF.time = types.SimpleNamespace(monotonic=lambda: 5.0)
print("  appears after a while ->", asyncio.run(follow("Solar.Fields.-.Earthshine.2012.FLAC-GRP", "h1")), "| refreshes:", SEEN["refresh"])
SEEN["listed"] = 0; SEEN["refresh"] = 0
TR.remember("hq", 222); TR.quiet("hq")
print("  background download   ->", asyncio.run(follow("Solar.Fields.-.Earthshine.2012.FLAC-GRP", "hq")), "| no ping, the message still comes")
SEEN["listed"] = 0; SEEN["refresh"] = 0
print("  never appears         ->", asyncio.run(follow("Some Other Band - Unheard (2020) [FLAC]", "h2")), "| refreshes:", SEEN["refresh"])
print("  already there         ->", [s[:2] for s in asyncio.run(follow("Solar Fields - Movements 2005 FLAC", "h3"))])
calls = []
os.environ["JELLYFIN_REFRESH_ON_COMPLETE"] = "false"
LF.follow_up = lambda *a: calls.append(a)
LF.start(Notes(), {"name": "Solar Fields - Movements", "category": "Music"})
print("  turned off -> follow-up started:", bool(calls))
del os.environ["JELLYFIN_REFRESH_ON_COMPLETE"]
LF.start(Notes(), {"name": "x", "category": "PC"})
print("  other category -> follow-up started:", bool(calls))
