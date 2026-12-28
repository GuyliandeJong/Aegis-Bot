"""Deletes albums the music jobs downloaded, after a while, unless you like them."""

import asyncio
import time
from datetime import datetime

from discord.utils import escape_markdown

from core.base_monitor import BaseMonitor
from modules.jellyfin.jellyfin_service import JellyfinDownloadError, JellyfinService
from modules.music import rotation
from modules.torrents.held_torrents import add_holder
from modules.torrents.qbittorrent_service import QBittorrentService
from utils.logger import logger


# The seeding cleanup must not take these torrents away first.
add_holder(rotation.held)


class RotationMonitor(BaseMonitor):
    """
    Once a day, from noon: announces the albums whose time is almost over
    and deletes the ones that were announced and are still not kept.

    Only albums the discovery or the daily mixes downloaded, and only
    through qBittorrent, which deletes the torrent with its files; the bot
    has no access to the music folder. An album stays when the Jellyfin
    user JELLYFIN_1_USER likes it or one of its tracks, or when it was kept
    with /music keep. When anything needed to know that cannot be read,
    nothing is deleted.

    .env:
        MUSIC_ROTATE_DAYS   days an album stays (14 to 365); 0, the
                            default, is off: deleting cannot be undone
    """

    # Posts in TORRENT_CHANNEL_ID when that is set.
    channel_area = "torrents"

    INTERVAL = 900
    TIMEOUT = 600

    # Well away from the nightly mixes, which would still use the tracks.
    HOUR = 12
    RETRY = 3600

    # Most albums announced in one message, so that none is cut off.
    MOST = 15

    # qBittorrent deletes the files after it has answered.
    PAUSE = 15

    def __init__(self, notification_service):
        self.notification_service = notification_service

    @staticmethod
    def _now() -> datetime:
        return datetime.now()

    async def check(self):
        if not rotation.days():
            return

        now = self._now()
        state = rotation.state()

        if now.hour < self.HOUR or state["day"] == now.strftime("%Y-%m-%d") or now.timestamp() < float(state["next"]):
            return

        try:
            await self.run(state, now.timestamp())
        except Exception as ex:
            # Nothing is deleted on a guess: try again in an hour.
            logger.warning("[MusicRotation] Nothing more is deleted now, trying again in an hour: %s: %s", type(ex).__name__, ex)
            state["next"] = now.timestamp() + self.RETRY
        else:
            state["day"], state["next"] = now.strftime("%Y-%m-%d"), 0

        rotation.write(rotation.STATE_FILE, state)

    async def run(self, state: dict, now: float) -> None:
        soon = [
            p for p in rotation.present()
            if p["hash"] not in state["stays"] and rotation.leaves(p, {}) - now <= rotation.NOTICE_DAYS * rotation.DAY
        ]

        if not soon:
            return

        jellyfin, qbittorrent = JellyfinService(), QBittorrentService()

        try:
            torrents = {str(t.get("hash") or "").lower(): t for t in await qbittorrent.get_torrents()}
            server, liked, albums = await self._library(jellyfin)
            announce, deleted, stays = [], [], []

            for pick in soon:
                info_hash = pick["hash"]
                torrent = torrents.get(info_hash)

                if torrent is None:
                    # An empty list is more likely a qBittorrent that is starting.
                    if torrents and len(stays) < self.MOST:
                        stays.append((pick, "its torrent is no longer in qBittorrent"))
                    continue

                if str(torrent.get("category") or "") != "Music":
                    stays.append((pick, "its torrent was moved to another category"))
                    continue

                folder = rotation.folder_of(torrent)

                # Read again for each album: it may have been kept a moment ago.
                if info_hash in rotation.kept() or rotation.inside(folder, liked):
                    state["notice"].pop(info_hash, None)
                    continue

                if float(torrent.get("progress") or 0) < 1 or not rotation.inside(folder, albums):
                    # Whether it is liked cannot be known.
                    logger.info("[MusicRotation] %s - %s is not found in Jellyfin; it is left alone.", pick["artist"], pick["album"])
                    continue

                if info_hash not in state["notice"]:
                    # The rest follows tomorrow.
                    if len(announce) < self.MOST:
                        announce.append(pick)
                elif rotation.leaves(pick, state["notice"]) <= now:
                    await qbittorrent.delete_torrent(info_hash, delete_files=True)
                    logger.info("[MusicRotation] Deleted %s - %s.", pick["artist"], pick["album"])
                    state["removed"][info_hash] = int(now)
                    state["notice"].pop(info_hash, None)
                    # At once: a failure further on must not lose this.
                    rotation.write(rotation.STATE_FILE, state)
                    deleted.append(pick)

            if deleted:
                await asyncio.sleep(self.PAUSE)
                await jellyfin.refresh(server)
        finally:
            await qbittorrent.close()
            await jellyfin.close()

        if not (announce or deleted or stays):
            return

        announced = {p["hash"]: int(now) for p in announce}

        if await self._post(announce, announced, deleted, stays) is None:
            # Not announced, so not deleted either.
            logger.warning("[MusicRotation] The message was not posted; it is tried again tomorrow.")
            return

        state["notice"].update(announced)
        state["stays"].update({p["hash"]: int(now) for p, _why in stays})

    @staticmethod
    async def _library(service: JellyfinService) -> tuple[str, list[dict], list[dict]]:
        """(server, what the user likes, every album); raises when any of it cannot be read."""
        primary = service.primary_server()
        user_id = await service.find_user_id(primary.name, primary.user) if primary and primary.user else None

        if not user_id:
            raise JellyfinDownloadError("The Jellyfin user (JELLYFIN_1_USER) was not found.")

        liked = await service.liked_music(primary.name, user_id)

        return primary.name, liked, await service.list_library(primary.name, "MusicAlbum")

    async def _post(self, announce: list[dict], announced: dict, deleted: list[dict], stays: list[tuple[dict, str]]):
        def name(pick):
            return f"• **{escape_markdown(pick['artist'])}** — {escape_markdown(pick['album'])}"

        parts = []

        if announce:
            parts.append(
                "**Leaving soon**\n"
                + "\n".join(f"{name(p)} · <t:{int(rotation.leaves(p, announced))}:D>" for p in announce)
                + "\nTo keep one, like the album or any song of it in your music app, or use `/music keep`."
            )

        if deleted:
            parts.append("**Deleted**\n" + "\n".join(map(name, deleted)))

        if stays:
            parts.append("**Stay for good**\n" + "\n".join(f"{name(p)} ({why})" for p, why in stays))

        # Not muted by maintenance or quiet hours: an album is only deleted after its notice.
        return await self.notification_service.info(
            title="Music Rotation", description="\n\n".join(parts)[:4000], exempt=True
        )


def due_text(pick: dict, state: dict, kept: dict) -> str:
    """What the rotation will do with a pick, for /music picks; "" when it is off."""
    info_hash = pick.get("hash")

    if info_hash in state["removed"]:
        return "deleted"

    if info_hash in kept:
        return "kept"

    if not rotation.days() or not info_hash or info_hash in state["stays"]:
        return ""

    when = max(rotation.leaves(pick, state["notice"]), time.time())

    return f"leaves <t:{int(when)}:d> unless liked"
