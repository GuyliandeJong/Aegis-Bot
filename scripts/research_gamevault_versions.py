"""
Research for game version tracking (see docs/roadmap.md): what the real
library looks like to the update checker. A temporary, read-only tool:
it asks GameVault, qBittorrent and Jackett, writes nothing and changes
nothing. It prints counts, game titles and release names, never
settings or keys.

Run it inside the bot's container (the project is mounted at /app):

    docker exec -w /app aegis-bot python scripts/research_gamevault_versions.py --limit 25

    --limit N    search only the first N games (by title), to see how long a
                 full run takes (about 5 to 20 seconds per game)
    --followed   only the games the current settings would follow

It uses the same code as the weekly check (modules/gamevault), so what
it shows is what the bot would do.
"""

import asyncio
import collections
import os
import sys
import time

sys.path.insert(0, "/app")

from dotenv import load_dotenv

load_dotenv("/app/.env")

from modules.gamevault import tracking, update_engine, update_monitor
from modules.gamevault.gamevault_service import GameVaultService


async def qbittorrent_facts() -> None:
    """Where PC downloads are saved and what a finished one looks like."""
    from modules.torrents.qbittorrent_service import QBittorrentService

    service = QBittorrentService()

    try:
        save_path = await service.get_storage_path("PC")
        torrents = await service.get_torrents(category="PC")
    except Exception as ex:
        print("qBittorrent not read:", type(ex).__name__)
        return
    finally:
        await service.close()

    print(f"qBittorrent: PC category saves to {save_path!r}; {len(torrents)} PC torrent(s); "
          f"PC_GAMES_DIR={os.getenv('PC_GAMES_DIR', '')!r}")
    done = [t for t in torrents if float(t.get("progress", 0) or 0) >= 1.0]

    for torrent in done[:3]:
        print(f"  example: name={torrent.get('name', '')[:60]!r} content_path={torrent.get('content_path', '')!r}")


async def main(limit: int, followed_only: bool) -> None:
    service = GameVaultService()
    games = await service.library()
    entries = update_engine.group_library(games)
    progresses = await service.progresses()
    print(f"GameVault: {len(games)} entries -> {len(entries)} games "
          f"({sum(1 for e in entries.values() if e['installer'])} from installer folders)")

    extensions = collections.Counter(
        os.path.splitext(update_engine.game_path(g))[1].lower() or "(none)" for g in games
    )
    print("file extensions:", dict(extensions.most_common(8)))
    print("play states per GameVault user:",
          dict(collections.Counter((p["user"], p["state"]) for p in progresses)) or "none recorded")
    state = tracking.load()
    tracked = tracking.tracked(entries, progresses, state)
    print(f"followed with the current settings (GAMEVAULT_TRACK_USER={tracking.track_user()!r}): {len(tracked)}")
    await qbittorrent_facts()

    keys = sorted(tracked if followed_only else entries, key=lambda k: entries[k]["title"].lower())

    if limit:
        keys = keys[:limit]

    started = time.time()
    checks, _entries, _torrents, _tracked = await update_monitor.collect(keys, state)
    print(f"searched {len(checks)} game(s) in {int(time.time() - started)} s")
    totals = collections.Counter()
    lines = []

    for check in checks:
        totals["baseline: " + check.source] += 1
        totals["you have: " + check.have.kind] += 1
        totals["search failed"] += bool(check.error)
        totals["found a matching release"] += bool(check.matched)
        updates = sum(1 for c in check.candidates if c.confidence == "update")
        totals["with a newer version number"] += bool(updates)
        totals["with a possibly newer release"] += bool(check.candidates and not updates)

        if check.candidates:
            best = check.candidates[0]
            result = best.result
            lines.append(
                f"{check.title[:32]:32} {best.confidence:6} have {check.have.describe():20} "
                f"base {check.source:12} {check.baseline.strftime('%Y-%m-%d') if check.baseline else 'unknown'}\n"
                f"      release {str(result.get('title', ''))[:110]}\n"
                f"      {str(result.get('publish_date', ''))[:16]} · {result.get('indexer', '')} · "
                f"{int(result.get('seeders') or 0)} seeders · {len(check.candidates)} candidate(s)"
            )

    for name, count in sorted(totals.items()):
        print(f"  {name}: {count}")

    unmatched = [c for c in checks if not c.matched and not c.error]
    print(f"games where nothing matched ({len(unmatched)}; searched text and how many releases came back):")

    for check in unmatched[:25]:
        print(f"  {check.title[:40]:40} searched {check.searched[:34]!r:36} releases {check.found}")

    print("games with something newer (up to 20):")

    for line in lines[:20]:
        print("  " + line)


if __name__ == "__main__":
    argv = sys.argv
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 0
    async def run() -> None:
        try:
            await main(limit, "--followed" in argv)
        finally:
            from modules.torrents.qbittorrent_service import QBittorrentService

            await QBittorrentService.shutdown()

    asyncio.run(run())
