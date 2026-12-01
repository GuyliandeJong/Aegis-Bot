"""Twice a day, look again for the titles on people's watchlists."""

import asyncio
import json
import time

import discord

from config.paths import DATA_DIR
from config.settings import settings
from core.base_monitor import BaseMonitor
from modules.torrents import watchlist
from modules.jellyfin.jellyfin_service import JellyfinService
from utils.logger import logger


class WatchlistMonitor(BaseMonitor):
    """
    Searches Jellyfin and Jackett for every watchlist entry.

    Jellyfin is asked first: a title that appeared on any configured
    server counts as found, and is removed from the watchlist, since it
    is there. Otherwise Jackett is searched exactly as `/torrent search`
    does, including the broadened fallback search and its relevance
    filter. Releases found there are announced to the owner, but the
    entry stays on the watchlist: the releases found are remembered, so
    only a release not seen before is announced again, and the entry is
    removed when the title has been downloaded (the torrent monitor
    calls watchlist.downloaded() when a matching torrent completes).
    """

    STATE_FILE = DATA_DIR / "watchlist_monitor_state.json"

    INTERVAL = 600
    TIMEOUT = 1800

    # Twice a day.
    EVERY = 12 * 60 * 60

    # Pause between entries, so the indexers are not hit in a burst.
    PAUSE = 5

    def __init__(self, notification_service):
        self.notification_service = notification_service
        self.last_run = 0.0
        self.load_state()

    def load_state(self):
        try:
            if self.STATE_FILE.exists():
                data = json.loads(self.STATE_FILE.read_text())
                self.last_run = float(data.get("last_run") or 0)
        except Exception as ex:
            logger.error("[Watchlist] Failed to load state: %s", ex)

    def save_state(self):
        try:
            self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps({"last_run": self.last_run}))
            temporary.replace(self.STATE_FILE)
        except Exception as ex:
            logger.error("[Watchlist] Failed to save state: %s", ex)

    @staticmethod
    def _now() -> float:
        return time.time()

    def _searcher(self):
        """The `/torrent` cog, whose search logic is reused."""
        return self.notification_service.bot.get_cog("Torrent")

    async def check(self):
        entries = watchlist.all_entries()

        if not entries:
            return

        if self._now() - self.last_run < self.EVERY:
            return

        searcher = self._searcher()

        if searcher is None:
            return

        self.last_run = self._now()
        self.save_state()

        logger.info("[Watchlist] Checking %d title(s).", len(entries))

        for index, entry in enumerate(entries):
            if index:
                await asyncio.sleep(self.PAUSE)

            try:
                found, keys, on_jellyfin = await self.scan(searcher, entry)
            except Exception as ex:
                logger.warning(
                    "[Watchlist] Checking '%s' failed: %s",
                    entry["query"],
                    ex,
                )
                continue

            if not found:
                continue

            await self.announce(entry, found, on_jellyfin)

            if on_jellyfin:
                # It is on a server now: there is nothing left to wait for.
                watchlist.remove(entry["id"])
            else:
                watchlist.mark_seen(entry["id"], keys)

    async def look_for(self, searcher, entry: dict) -> str | None:
        """Return a description of where the title was found, or None."""
        return (await self.scan(searcher, entry))[0]

    async def scan(self, searcher, entry: dict) -> tuple[str | None, list[str], bool]:
        """
        (what was found or None, the keys of every release the search
        returned, whether it is on Jellyfin).
        """
        if entry["category"] in {"Movies", "Series"}:
            service = JellyfinService()

            try:
                matches = await service.find_matches(
                    entry["query"],
                    entry["category"],
                )
            finally:
                await service.close()

            if matches:
                servers = ", ".join(str(m.get("server")) for m in matches)
                return f"It is on Jellyfin now: **{servers}**.", [], True

        results, _errors, _searched, _broadened = (
            await searcher._find_torrents(
                entry["query"],
                entry["category"],
            )
        )

        keys = [watchlist.result_key(result) for result in results]

        # Releases the person already saw and passed on do not count.
        seen = set(entry.get("seen") or [])
        results = [
            result
            for result in results
            if watchlist.result_key(result) not in seen
        ]

        if results:
            new = "new " if seen else ""

            return (
                f"{len(results)} {new}torrent result"
                f"{'s' if len(results) != 1 else ''} found.",
                keys,
                False,
            )

        return None, keys, False

    async def announce(self, entry: dict, found: str, on_jellyfin: bool = False) -> None:
        bot = self.notification_service.bot

        channel = None

        if str(entry.get("channel_id") or "").isdigit():
            channel = bot.get_channel(int(entry["channel_id"]))

        if channel is None:
            channel = bot.get_channel(settings.ALERT_CHANNEL_ID)

        if channel is None:
            logger.error("[Watchlist] No channel to announce in.")
            return

        # Imported here: monitors load before the command modules.
        from modules.torrents.torrent.watchlist import WatchlistFoundView

        view = WatchlistFoundView(bot, entry)

        logger.info(
            "[Watchlist] Found '%s' for user %s.",
            entry["query"],
            entry["user_id"],
        )

        if on_jellyfin:
            outcome = (
                f"It was on your watchlist ({entry['category']}) and has "
                "been removed from it. Press **Show results** to search now."
            )
        else:
            outcome = (
                f"It stays on your watchlist ({entry['category']}) until "
                "you have downloaded it; only a release you have not "
                "seen is announced again. Press **Show results** to "
                "search now."
            )

        view.message = await channel.send(
            content=f"<@{entry['user_id']}>",
            embed=discord.Embed(
                title=f"Found: {entry['query']}",
                description=f"{found}\n\n{outcome}",
                color=discord.Color.green(),
            ),
            view=view,
            allowed_mentions=discord.AllowedMentions(users=True),
        )
