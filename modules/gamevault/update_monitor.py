"""Once a week, looks for newer releases of the games you follow."""

import os
import time

from config.paths import DATA_DIR
from config.settings import settings
from core.base_monitor import BaseMonitor
from modules.gamevault import tracking, update_engine
from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
from modules.gamevault.update_view import MAX_LISTED, UpdatesView, describe
from modules.torrents.jackett_service import JackettService
from modules.torrents.qbittorrent_service import QBittorrentService
from modules.torrents.torrent_requesters import remember
from utils.logger import logger


def _flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def jackett_configured() -> bool:
    return bool(
        os.getenv("JACKETT_URL", "").strip() and os.getenv("JACKETT_API_KEY", "").strip()
    )


async def load_tracked(state: dict | None = None):
    """
    The library by game and which games are tracked, without searching.

    Returns (entries, tracked, state). Raises GameVaultError when
    GameVault cannot be read; play states that cannot be read only mean
    that just pinned games are tracked.
    """
    state = state if state is not None else tracking.load()
    service = GameVaultService()
    entries = update_engine.group_library(await service.library())

    try:
        progresses = await service.progresses()
    except GameVaultError as ex:
        logger.warning("[GameVault] Play states not read: %s", ex)
        progresses = []

    return entries, tracking.tracked(entries, progresses, state), state


async def collect(keys: list[str] | None = None, state: dict | None = None):
    """
    Check the tracked games (or `keys`) now.

    Returns (checks, entries, torrents, tracked): the results, the
    library by game, qBittorrent's torrents and {key: why tracked}.
    Raises GameVaultError when GameVault cannot be read. A failure of
    qBittorrent only weakens the baseline.
    """
    entries, tracked, state = await load_tracked(state)
    chosen = [key for key in (keys if keys is not None else tracked) if key in entries]

    torrents = []
    qbittorrent = QBittorrentService()

    try:
        torrents = await qbittorrent.get_torrents()
    except Exception as ex:
        logger.warning("[GameVault] qBittorrent not read: %s", type(ex).__name__)
    finally:
        await qbittorrent.close()

    jackett = JackettService()

    try:
        checks = await update_engine.check_games(
            chosen, entries, jackett, torrents, os.getenv("PC_GAMES_DIR", "")
        )
    finally:
        await jackett.close()

    return checks, entries, torrents, tracked


class UpdateMonitor(BaseMonitor):
    """
    Every GAMEVAULT_UPDATE_DAYS days (default 7) searches Jackett for
    each tracked game (see tracking.py) and posts "Game Updates
    Available" with the releases that look newer, each announced once.

    GAMEVAULT_UPDATE_CHECKS=true turns it on; it is off by default.
    With GAMEVAULT_UPDATE_AUTO_DOWNLOAD=true a release whose version or
    build is higher than yours is also added to qBittorrent (category
    PC) by itself; a release that is only newer by date never is.
    """

    INTERVAL = 3600
    TIMEOUT = 3 * 3600

    def __init__(self, notification_service):
        self.notification_service = notification_service

    @staticmethod
    def enabled() -> bool:
        return _flag("GAMEVAULT_UPDATE_CHECKS")

    @staticmethod
    def days() -> int:
        try:
            return max(1, int(os.getenv("GAMEVAULT_UPDATE_DAYS", "7")))
        except ValueError:
            return 7

    async def check(self):
        if not self.enabled() or not GameVaultService().configured:
            return

        if not jackett_configured():
            logger.warning("[GameVault] Update checks need JACKETT_URL and JACKETT_API_KEY.")
            return

        state = tracking.load()

        if time.time() - state["last_run"] < self.days() * 86400:
            return

        # Remembered before the run, so a crash does not start it again
        # every hour.
        state["last_run"] = time.time()
        tracking.save(state)

        # The check takes minutes; /gamevault track may change the state
        # meanwhile, so it is read again before anything is written.
        try:
            checks, _entries, torrents, _tracked = await collect()
        except GameVaultError as ex:
            logger.warning("[GameVault] Update check skipped: %s", ex)
            return

        await self.announce(checks, torrents)

    async def announce(self, checks: list, torrents: list[dict]) -> None:
        state = tracking.load()
        fresh = []

        for check in checks:
            seen = tracking.announced(state, check.key)
            new = [
                candidate
                for candidate in check.candidates
                if update_engine.release_key(candidate.result) not in seen
            ]

            if not new:
                continue

            check.candidates = new
            fresh.append(check)

        if not fresh:
            return

        notes = {}

        if _flag("GAMEVAULT_UPDATE_AUTO_DOWNLOAD"):
            have = {str(t.get("hash", "")).lower() for t in torrents}

            for check in fresh:
                notes[check.key] = await self.auto_download(check, have, state)

        for check in fresh:
            for candidate in check.candidates:
                tracking.mark_announced(
                    state, check.key, update_engine.release_key(candidate.result), check.title
                )

        # Saved before the message goes out: a download that was added must
        # be remembered whatever happens to the message.
        tracking.save(state)

        shown = fresh[:MAX_LISTED]
        description = "\n\n".join(describe(c, notes.get(c.key, "")) for c in shown)

        if len(fresh) > len(shown):
            description += f"\n\n…and {len(fresh) - len(shown)} more game(s)."

        view = UpdatesView(self.notification_service.bot, shown)
        # A scheduled report, like the weekly summary: quiet hours and
        # maintenance do not hold it, since a held message loses its buttons.
        view.message = await self.notification_service.info(
            title="Game Updates Available",
            description=description[:4000],
            exempt=True,
            view=view,
        )

    async def auto_download(self, check, have: set[str], state: dict) -> str:
        """Add the best release when it is clearly a newer version; a note."""
        best = check.candidates[0]
        result = best.result

        if best.confidence != "update":
            return ""

        info_hash = str(result.get("info_hash") or "").lower()

        if info_hash and info_hash in have:
            return "Already in qBittorrent."

        url = result.get("magnet") or result.get("source_url")

        if not url:
            return ""

        qbittorrent = QBittorrentService()

        try:
            added = await qbittorrent.add_torrent(magnet_url=url, category="PC")
        except Exception as ex:
            logger.warning("[GameVault] Auto-download failed: %s", type(ex).__name__)
            return "Adding it to qBittorrent failed."
        finally:
            await qbittorrent.close()

        if not added:
            return "qBittorrent did not confirm the download."

        remember(added, settings.DISCORD_USER_ID)
        tracking.mark_downloaded(
            state,
            check.key,
            {
                "hash": str(added).lower(),
                "title": check.title,
                "release": result.get("title", ""),
                "version": best.label(),
                "added": int(time.time()),
            },
        )
        logger.info("[GameVault] Added an update of %s to qBittorrent.", check.title)

        return "Added to qBittorrent automatically."
