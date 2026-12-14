"""Music search, best match: a release is accepted when its title holds every word asked for (accents and "The" ignored), is not a discography, is seeded and states a size under the limit; the first such release in the ranked list is chosen, skipping those already in qBittorrent; the button appears on Music searches that have a query and nowhere else, adds the right release in one press, and says why when none passes; results already in qBittorrent are marked in the dropdown; the list of hashes is only asked for Music and an unreachable qBittorrent gives an empty list."""
import asyncio
import logging
import os
import sys
import types

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(
    ALERT_CHANNEL_ID=10, QBITTORRENT_HOST="h", QBITTORRENT_PORT=1, QBITTORRENT_TIMEOUT=5,
    QBITTORRENT_USERNAME="u", QBITTORRENT_PASSWORD="p", DISCORD_USER_ID="")
sys.modules["config.settings"] = c
for key in [k for k in os.environ if k.startswith("JELLYFIN_")]:
    del os.environ[key]
os.environ.update({"JACKETT_URL": "http://127.0.0.1:1", "JACKETT_API_KEY": "k"})

import discord
from modules.torrents import music_release as R
import modules.torrents.torrent.search as SM

GIB = 1024 ** 3


def release(title, number, size=400 * 1024 ** 2, seeders=5, **k):
    h = f"{number:040x}"
    return {"title": title, "magnet": f"magnet:?xt=urn:btih:{h}", "indexer": "rutracker", "seeders": seeders, "leechers": 1,
            "grabs": 0, "size": size, "info_hash": h, "uploader": "", "score": 100 - number, "trusted": False, **k}


class Cog:
    added = []
    def _truncate_name(self, text, n): return text[:n]
    def _source_name(self, name): return name
    async def _add(self, interaction, category, magnet): Cog.added.append((category, magnet))


class Interaction:
    def __init__(self, uid=1):
        self.user = types.SimpleNamespace(id=uid)
        self.log = []
        self.response = types.SimpleNamespace(defer=self._defer, send_message=self._send, is_done=lambda: bool(self.log))
        self.followup = types.SimpleNamespace(send=self._follow)
    async def _defer(self, **k): self.log.append(("defer",))
    async def _send(self, content=None, **k): self.log.append(("send", content, k.get("ephemeral")))
    async def _follow(self, content=None, **k): self.log.append(("follow", content))


def view(results, category="Music", query="Sigur Rós Ágætis byrjun", have=None):
    return SM.TorrentSearchView(owner_id=1, category=category, results=results, torrent_cog=Cog(), query=query, have=have)


def labels(v): return [getattr(b, "label", None) or "dropdown" for b in v.children]


async def main():
    print("== what counts as the release ==")
    ok = lambda wanted, title, **k: R.release_ok(wanted, release(title, 1, **k), 2 * GIB)
    print("  right one:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros - Agaetis Byrjun (1999) [FLAC]"))
    print("  a word missing:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros - Takk (2005) [FLAC]"))
    print("  other artist:", ok("Sigur Rós Ágætis byrjun", "Radiohead - Agaetis Byrjun [FLAC]"))
    print("  discography:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros - Discography 1994-2013 Agaetis Byrjun"), "| year span:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros 1999-2013 Agaetis Byrjun"))
    print("  no seeders:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros - Agaetis Byrjun", seeders=0), "| too big:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros - Agaetis Byrjun", size=3 * GIB), "| size unknown:", ok("Sigur Rós Ágætis byrjun", "Sigur Ros - Agaetis Byrjun", size=0))
    print("  small words ignored:", ok("The Cure Disintegration", "Cure - Disintegration (1989) FLAC"), "| only small words:", ok("The The", "The The - Mind Bomb"))
    print("  nothing asked:", ok("", "Anything"), "| punctuation:", ok("Mirror's Edge", "Mirrors Edge OST"), "|", ok("AC/DC Back in Black", "AC DC - Back In Black [FLAC]"))
    rs = [release("Sigur Ros - Discography [FLAC]", 1), release("Sigur Ros - Agaetis Byrjun (1999) [FLAC]", 2, seeders=0), release("Sigur Ros - Agaetis Byrjun (1999) [FLAC]", 3), release("Sigur Ros - Agaetis Byrjun (1999) [MP3]", 4)]
    print("  best index:", R.best_index("Sigur Rós Ágætis byrjun", rs, 2 * GIB), "| none:", R.best_index("Takk", rs, 2 * GIB))

    print("== the button ==")
    print("  Music with a query:", labels(view(rs)))
    print("  Movies:", labels(view(rs, "Movies")), "| Music without a query:", labels(view(rs, query=None)))
    Cog.added.clear()
    v = view(rs)
    press = Interaction()
    await next(b for b in v.children if getattr(b, "label", "") == "Download best match").callback(press)
    print("  one press adds:", [(cat, magnet.split("btih:")[1][-2:]) for cat, magnet in Cog.added], "| answered:", press.log[0])
    Cog.added.clear()
    v = view(rs, have={rs[2]["info_hash"].upper()})
    press = Interaction()
    await next(b for b in v.children if getattr(b, "label", "") == "Download best match").callback(press)
    print("  the best is already in qBittorrent: added", Cog.added, "|", press.log[-1][1][:80], "| ephemeral:", press.log[-1][2])
    v = view(rs, query="Takk")
    press = Interaction()
    await next(b for b in v.children if getattr(b, "label", "") == "Download best match").callback(press)
    print("  nothing passes:", press.log[-1][1][:70], "| added:", Cog.added)
    print("  the size limit in the message:", "4.00 GiB" in press.log[-1][1])

    print("== the marker ==")
    v = view(rs, have={rs[2]["info_hash"]})
    options = next(b for b in v.children if isinstance(b, discord.ui.Select)).options
    print("  marked:", [o.description.startswith("✓ in qBittorrent") for o in options])

    print("== the list of hashes ==")
    class Qbt:
        fail = False
        async def get_torrents(self):
            if Qbt.fail: raise RuntimeError("down")
            return [{"hash": "ABC123"}, {"hash": "def456"}]
        async def close(self): pass
    SM.QBittorrentService = Qbt
    cog = SM.TorrentSearchMixin
    print("  Music:", sorted(await cog._music_have("Music")), "| Movies, not asked:", await cog._music_have("Movies"))
    Qbt.fail = True
    print("  qBittorrent unreachable:", await cog._music_have("Music"))


asyncio.run(main())
