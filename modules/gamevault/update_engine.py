"""
Looks for newer releases of the games in GameVault.

For each game it works out what version you have and since when
(versions.have_version and baseline), searches Jackett for the game and
keeps the releases that look newer (versions.assess). The services are
passed in, so the monitor, the command and the checks all use the same
code.

The baseline, the date a release has to be newer than, is the first of:
- the matching qBittorrent download: its name also tells the version,
  and the day it was added is when you got it;
- the date of the file in the games folder;
- the day GameVault indexed the game (weak: a bulk index puts every
  game on the same day).
"""

import asyncio
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from modules.gamevault import versions
from modules.torrents import pc_library
from modules.torrents.release_name import pc_title
from utils.logger import logger


# Seconds between two searches, like the watchlist: the indexers (and
# the rutracker account behind them) are not hit in a burst.
PAUSE = 5


def parse_time(text) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None

    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def game_path(game: dict) -> str:
    """The file path of a game as GameVault reports it."""
    first = (game.get("versions") or [{}])[0] if game.get("versions") else {}

    return game.get("file_path") or first.get("file_path") or ""


def group_library(games: list[dict]) -> dict[str, dict]:
    """
    One entry per game, keyed by its normalised title. A folder of GOG
    installers is one game, not one per setup file.

    entry: {"title", "files" (paths below the files folder), "ids",
    "added" (earliest creation time), "installer"}
    """
    entries: dict[str, dict] = {}

    for game in games:
        relative = game_path(game).split("/files/", 1)[-1]
        parts = relative.split("/")
        base = parts[-1]
        installer = base.lower().startswith("setup") and base.lower().endswith(".exe")

        if installer and len(parts) > 1:
            title = re.sub(r"\s*\((?:19|20)\d{2}\)\s*$", "", pc_title(parts[0]))
        else:
            metadata = game.get("metadata") if isinstance(game.get("metadata"), dict) else {}
            title = metadata.get("title") or game.get("title") or base

        key = pc_library.normalise(title)

        if not key:
            continue

        entry = entries.setdefault(
            key,
            {"title": title, "files": [], "ids": [], "added": None, "installer": installer},
        )
        entry["files"].append(relative)
        entry["ids"].append(game.get("id"))
        added = parse_time(game.get("created_at"))

        if added and (entry["added"] is None or added < entry["added"]):
            entry["added"] = added

    return entries


def baseline(entry: dict, torrents: list[dict], games_dir: str) -> tuple[datetime | None, str, str]:
    """(date, where it came from, the matching torrent's name or "")."""
    best = None

    for torrent in torrents:
        name = torrent.get("name", "")

        if pc_library.matches(entry["title"], name):
            added = datetime.fromtimestamp(torrent.get("added_on", 0), timezone.utc)

            if best is None or added > best[0]:
                best = (added, name)

    if best:
        return best[0], "qBittorrent", best[1]

    for name in entry["files"]:
        try:
            stamp = (Path(games_dir) / name).stat().st_mtime
        except OSError:
            continue

        return datetime.fromtimestamp(stamp, timezone.utc), "file date", ""

    return entry["added"], "GameVault", ""


def search_query(title: str) -> str:
    """
    What to search for: the title without a year in parentheses, and
    without what follows a " + " ("Brotato + Abysmal Terrors" is the game
    and its DLC; the releases are called after the game).
    """
    query = re.sub(r"\s*\((?:19|20)\d{2}\)\s*$", "", pc_title(title))
    query = re.split(r"\s+\+\s+", query, maxsplit=1)[0].strip()

    return query or title


# Console releases are not Windows games: "[PS4] Bomb Rush Cyberfunk
# [1.03]" is no update of the PC game. A word of the search itself is
# never counted, as for cam releases.
CONSOLE_WORDS = {
    "ps2", "ps3", "ps4", "ps5", "psp", "psvita", "vita", "xbox", "xbox360", "x360",
    "xboxone", "xbone", "switch", "nsw", "wii", "wiiu", "3ds", "nds",
}


def is_console(title: str, query: str) -> bool:
    def words(text):
        return set(re.findall(r"[a-z0-9]+", str(text).lower()))

    return bool((CONSOLE_WORDS & words(title)) - words(query))


def release_key(result: dict) -> str:
    """A stable name for a release, to announce each only once."""
    return str(result.get("info_hash") or "").lower() or (
        f"{pc_library.normalise(result.get('title', ''))}:{result.get('size', 0)}"
    )


@dataclass
class Check:
    """What one game's check found."""

    key: str
    title: str
    have: versions.Have
    baseline: datetime | None
    source: str
    torrent_name: str
    searched: str
    files: list = field(default_factory=list)
    found: int = 0
    matched: int = 0
    candidates: list = field(default_factory=list)
    error: str = ""


async def check_entry(key: str, entry: dict, jackett, torrents: list[dict], games_dir: str) -> Check:
    names = [os.path.basename(name) for name in entry["files"]]
    base_date, source, torrent_name = baseline(entry, torrents, games_dir)

    if torrent_name:
        names.append(torrent_name)

    check = Check(
        key=key,
        title=entry["title"],
        have=versions.have_version(names),
        baseline=base_date,
        source=source,
        torrent_name=torrent_name,
        searched=search_query(entry["title"]),
        files=[os.path.basename(name) for name in entry["files"]],
    )

    try:
        results, errors = await jackett.search(check.searched)
    except Exception as ex:
        check.error = type(ex).__name__
        return check

    if not results and errors:
        check.error = "every indexer failed"
        return check

    check.found = len(results)

    # A release you already have is not an update, however the indexer
    # dates it: the same hash, or the very name of your torrent.
    owned = {str(t.get("hash", "")).lower() for t in torrents} - {""}
    names = {str(t.get("name", "")).strip().lower() for t in torrents}
    results = [
        result
        for result in results
        if str(result.get("info_hash") or "").lower() not in owned
        and str(result.get("title", "")).strip().lower() not in names
    ]
    matching = [
        result
        for result in results
        if not is_console(result.get("title", ""), check.searched)
        and pc_library.matches(check.searched, pc_title(result.get("title", "")))
    ]
    check.matched = len(matching)

    # A release nobody seeds cannot be downloaded.
    alive = [result for result in matching if int(result.get("seeders") or 0) > 0]
    check.candidates = versions.assess(check.have, base_date, alive)

    return check


async def check_games(
    keys: list[str],
    entries: dict[str, dict],
    jackett,
    torrents: list[dict],
    games_dir: str,
    pause: float | None = None,
) -> list[Check]:
    """Check the given games one after the other, PAUSE seconds apart."""
    pause = PAUSE if pause is None else pause
    checks = []

    for index, key in enumerate(keys):
        checks.append(await check_entry(key, entries[key], jackett, torrents, games_dir))

        if index + 1 < len(keys):
            await asyncio.sleep(pause)

    logger.info("[GameVault] Checked %s game(s) for newer versions.", len(checks))

    return checks
