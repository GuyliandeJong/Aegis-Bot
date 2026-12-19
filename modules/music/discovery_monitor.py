"""Once a day, pick new albums from your ListenBrainz listening and download them."""

import asyncio
import json
import math
import os
import time

from discord.utils import escape_markdown

from config.paths import DATA_DIR
from config.settings import settings
from core.base_monitor import BaseMonitor
from modules.jellyfin import music_library
from modules.jellyfin.jellyfin_service import JellyfinService
from modules.music import discovery
from modules.music.progress import Progress, say
from modules.music.listenbrainz_service import ListenBrainzError, ListenBrainzService
from modules.torrents.jackett_service import magnet_of
from modules.torrents.qbittorrent_service import QBittorrentService
from modules.torrents.torrent_requesters import quiet, remember
from utils.formatting import format_bytes
from utils.logger import logger

GIB = 1024 ** 3


def _int(name: str, default: int, low: int = 0) -> int:
    try:
        return max(low, int(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


class DiscoveryMonitor(BaseMonitor):
    """
    Finds albums by artists new to you and adds them to qBittorrent.

    Your most played artists (ListenBrainz, the last three months, only
    those it has an artist id for) are the seeds; their similar artists you have never played are the candidates,
    and an album already in the primary Jellyfin library is left out. For each the best known studio album is searched for exactly as
    `/torrent search` does for Music (lossless first). A release is only
    taken when it is that album, one album and not over the size limit.

    .env:
        LISTENBRAINZ_USER, LISTENBRAINZ_TOKEN
                                       where the listening is read
        MUSIC_DISCOVERY                dry (default): once a week, say what
                                       would be downloaded and add nothing;
                                       true: download; false: off
        MUSIC_DISCOVERY_WEEKLY_ALBUMS  most albums per week (default 5)
        MUSIC_DISCOVERY_WEEKLY_GB      most GiB per week (default 10)
        MUSIC_DISCOVERY_MAX_ALBUM_GB   largest album, GiB (default 2)
    """

    # Posts in TORRENT_CHANNEL_ID when that is set.
    channel_area = "torrents"

    STATE_FILE = DATA_DIR / "music_discovery_state.json"

    INTERVAL = 600
    TIMEOUT = 1800

    EVERY = 24 * 60 * 60
    DRY_EVERY = 7 * 24 * 60 * 60

    # Albums added per run, so a week's cap is spread over the days.
    PER_RUN = 2

    # Candidates searched per run, each a search of every indexer.
    MAX_SEARCHES = 8

    SEEDS = 10
    SIMILAR = 25

    # Similar artists are asked for this many seeds at a time: each call
    # takes a few seconds, ten in a row took most of a run. A few at once
    # is still gentle on ListenBrainz's volunteer-run servers.
    PARALLEL = 3

    # An artist with nothing found is not tried again for this long.
    RETRY = 30 * 24 * 60 * 60

    # Pause between two searches, so the indexers are not hit in a burst.
    PAUSE = 5

    def __init__(self, notification_service):
        self.notification_service = notification_service
        self.state = {"last_run": 0, "picked": [], "skipped": {}}
        self.load_state()

    def load_state(self):
        try:
            if self.STATE_FILE.exists():
                data = json.loads(self.STATE_FILE.read_text())

                if isinstance(data, dict):
                    self.state.update(data)
        except Exception as ex:
            logger.error("[MusicDiscovery] Failed to load state: %s", ex)

    def save_state(self):
        try:
            self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state, indent=4))
            temporary.replace(self.STATE_FILE)
        except Exception as ex:
            logger.error("[MusicDiscovery] Failed to save state: %s", ex)

    @staticmethod
    def mode() -> str:
        """"true", "dry" or "false"; anything else is the default, "dry"."""
        value = os.getenv("MUSIC_DISCOVERY", "dry").strip().lower()

        if value in {"1", "true", "yes", "on"}:
            return "true"

        return "false" if value in {"0", "false", "no", "off"} else "dry"

    @staticmethod
    def _now() -> float:
        return time.time()

    def _searcher(self):
        """The `/torrent` cog, whose search logic is reused."""
        return self.notification_service.bot.get_cog("Torrent")

    async def check(self):
        # `/music run` keeps its own copy of the state.
        self.load_state()
        mode = self.mode()

        if mode == "false" or not ListenBrainzService().configured:
            return

        every = self.DRY_EVERY if mode == "dry" else self.EVERY

        if self._now() - float(self.state.get("last_run") or 0) < every:
            return

        await self.run()

    async def run(self, progress: Progress = None) -> dict:
        """
        One round of picking. Returns {"added": [...], "would": [...],
        "note": why nothing was picked or ""}; each pick is {"artist",
        "album", "release", "size", "because", "hash"}.
        """
        self.load_state()
        mode = self.mode()
        now = self._now()
        outcome = {"added": [], "would": [], "note": ""}
        searcher = self._searcher()

        if searcher is None:
            outcome["note"] = "The torrents module is not running."
            return outcome

        weekly_albums = _int("MUSIC_DISCOVERY_WEEKLY_ALBUMS", 5)
        weekly_bytes = _int("MUSIC_DISCOVERY_WEEKLY_GB", 10) * GIB
        albums_left, bytes_left = discovery.room(self.state["picked"], now, weekly_albums, weekly_bytes)

        if albums_left <= 0 or bytes_left <= 0:
            outcome["note"] = "This week's limit is reached."
            self.state["last_run"] = now
            self.save_state()
            return outcome

        # A failed run is tried again in an hour, not tomorrow.
        self.state["last_run"] = now
        started = time.monotonic()
        await say(progress, "Reading your listening from ListenBrainz and looking for similar artists…")

        try:
            found = await self._candidates(now)
        except ListenBrainzError as ex:
            self.state["last_run"] = now - (self.DRY_EVERY if mode == "dry" else self.EVERY) + 3600
            self.save_state()
            logger.warning("[MusicDiscovery] %s", ex)
            outcome["note"] = str(ex)
            return outcome

        reading = time.monotonic() - started

        if not found:
            self.save_state()
            outcome["note"] = "No new artists to pick from yet (not enough listening, or nothing similar is new to you)."
            logger.info("[MusicDiscovery] No candidates; reading ListenBrainz took %.0f s.", reading)
            return outcome

        outcome = await self._download(found, mode, now, self.PER_RUN, outcome, searcher, progress)
        logger.info(
            "[MusicDiscovery] Run took %.0f s: %.0f s reading ListenBrainz (%d candidates), %.0f s searching and adding.",
            time.monotonic() - started, reading, len(found), time.monotonic() - started - reading,
        )

        return outcome

    async def fetch(self, found: list[dict], per_run: int = PER_RUN, progress: Progress = None) -> dict:
        """
        Download an album for each artist in `found` ([{"name", "mbid",
        "because"}], best first), within the same weekly limits as the
        discovery and with the same checks. Used by the daily mixes for
        artists they want but the library lacks. Returns what run() does.
        """
        self.load_state()
        now = self._now()
        outcome = {"added": [], "would": [], "note": ""}
        searcher = self._searcher()

        if searcher is None:
            outcome["note"] = "The torrents module is not running."
            return outcome

        albums_left, bytes_left = discovery.room(
            self.state["picked"], now, _int("MUSIC_DISCOVERY_WEEKLY_ALBUMS", 5), _int("MUSIC_DISCOVERY_WEEKLY_GB", 10) * GIB
        )

        if albums_left <= 0 or bytes_left <= 0:
            outcome["note"] = "This week's limit is reached."
            return outcome

        # An artist with nothing found recently is not searched for again.
        found = [
            c for c in found
            if c.get("mbid") and now - float(self.state["skipped"].get(discovery.normalise(c["name"]), 0)) >= self.RETRY
        ]

        if not found:
            outcome["note"] = "No artist to look for."
            return outcome

        return await self._download(found, "true", now, per_run, outcome, searcher, progress)

    async def _download(
        self, found: list[dict], mode: str, now: float, per_run: int, outcome: dict, searcher, progress: Progress = None
    ) -> dict:
        """Look for an album of each artist in `found` and add (or, in preview, name) up to `per_run`."""
        max_bytes = max(1, _int("MUSIC_DISCOVERY_MAX_ALBUM_GB", 2, 1)) * GIB
        albums_left, bytes_left = discovery.room(
            self.state["picked"], now, _int("MUSIC_DISCOVERY_WEEKLY_ALBUMS", 5), _int("MUSIC_DISCOVERY_WEEKLY_GB", 10) * GIB
        )
        have = await self._hashes()
        owned = await self._owned()
        service = ListenBrainzService()
        target = min(per_run, albums_left)
        searches = refused = 0

        for candidate in found:
            if len(outcome["added"]) + len(outcome["would"]) >= target or searches >= self.MAX_SEARCHES:
                break

            artist = candidate["name"]
            taken = {discovery.normalise(p["album"]) for p in self.state["picked"] if discovery.normalise(p["artist"]) == discovery.normalise(artist)}

            try:
                albums = (
                    discovery.album_choices(await service.top_albums(candidate["mbid"]), taken)
                    if candidate.get("mbid")
                    else []
                )
            except ListenBrainzError as ex:
                logger.warning("[MusicDiscovery] %s", ex)
                continue

            # An album already in the Jellyfin library is not downloaded
            # again, whether or not it was ever played.
            albums = [a for a in albums if music_library.best(f"{artist} {a}", owned) is None]

            pick = None

            for album in albums[:2]:
                if searches >= self.MAX_SEARCHES:
                    break

                searches += 1
                await say(progress, f"Looking for a release of {artist} — {album} ({len(outcome['added']) + len(outcome['would'])} of {target} found)…")
                release = await self._release(searcher, artist, album, min(max_bytes, bytes_left))

                if self.PAUSE:
                    await asyncio.sleep(self.PAUSE)

                if release is None:
                    continue

                info_hash = str(release.get("info_hash") or "").lower()

                if info_hash and info_hash in have:
                    continue

                pick = {
                    "artist": artist,
                    "album": album,
                    "release": str(release.get("title") or "")[:200],
                    "size": int(release.get("size") or 0),
                    "because": candidate["because"][:3],
                    "hash": "",
                    "_result": release,
                }
                break

            if pick is None:
                self.state["skipped"][discovery.normalise(artist)] = now
                continue

            result = pick.pop("_result")

            if mode == "true":
                await say(progress, f"Adding {artist} — {pick['album']} to qBittorrent…")
                added = await self._add(result)

                if not added:
                    refused += 1
                    continue

                pick["hash"] = str(added).lower()
                have.add(pick["hash"])
                bytes_left -= pick["size"]
                self.state["picked"].append({**pick, "time": int(now)})
                outcome["added"].append(pick)
            else:
                bytes_left -= pick["size"]
                outcome["would"].append(pick)

        self.state["picked"] = self.state["picked"][-200:]
        self.state["skipped"] = {k: v for k, v in self.state["skipped"].items() if now - v < self.RETRY}
        self.save_state()

        if not outcome["added"] and not outcome["would"]:
            outcome["note"] = (
                "qBittorrent did not accept the download."
                if refused
                else "No release was found for the artists looked at."
            )

        await self._report(outcome)

        return outcome


    @staticmethod
    async def _owned() -> list[dict]:
        """The albums of the primary Jellyfin library; none when it cannot be read."""
        service = JellyfinService()

        try:
            primary = service.primary_server()

            if primary is None:
                return []

            return await service.list_library(primary.name, "MusicAlbum")
        except Exception as ex:
            logger.warning("[MusicDiscovery] The Jellyfin albums could not be read: %s", type(ex).__name__)
            return []
        finally:
            await service.close()

    # The periods the seeds are read from, the first one that has artists.
    # "this_year", "this_month" and "this_week" are the current ones and are
    # calculated first; "quarter" is the last finished quarter, so a new
    # account has nothing there.
    SEED_PERIODS = ("this_year", "this_month", "this_week", "quarter", "all_time")

    async def _top(self, service: ListenBrainzService) -> list[dict]:
        """The artists to start from: your most played, from the statistics when they exist."""
        for period in self.SEED_PERIODS:
            rows = await service.top_artists(period, 50)

            if rows:
                return rows

        # No statistics yet (ListenBrainz calculates them after a while):
        # the latest listens are there at once.
        return await service.recent_artists(200)

    async def _candidates(self, now: float) -> list[dict]:
        """New artists similar to what is played, best first."""
        service = ListenBrainzService()
        top = await self._top(service)

        if not top:
            return []

        # Everything played so far: the statistics, and the latest listens
        # that the statistics of a new account do not hold yet.
        every = await service.top_artists("all_time", 1000) + await service.recent_artists(1000)
        known = {discovery.normalise(a["name"]) for a in top + every}
        known |= {discovery.normalise(p["artist"]) for p in self.state["picked"]}
        known |= {key for key, when in self.state["skipped"].items() if now - float(when) < self.RETRY}
        chosen = discovery.seeds(top, self.SEEDS)
        similar, failed = {}, 0
        gate = asyncio.Semaphore(self.PARALLEL)

        async def ask(seed):
            async with gate:
                return await service.similar(seed["mbid"], self.SIMILAR)

        answers = await asyncio.gather(*(ask(seed) for seed in chosen), return_exceptions=True)

        for seed, answer in zip(chosen, answers):
            if isinstance(answer, ListenBrainzError):
                failed += 1
                last = answer
            elif isinstance(answer, BaseException):
                raise answer
            else:
                similar[seed["name"]] = answer

        if failed == len(chosen):
            raise last

        return discovery.candidates(similar, {s["name"]: s["weight"] for s in chosen}, known)

    async def _release(self, searcher, artist: str, album: str, max_bytes: int) -> dict | None:
        try:
            results, _errors, _searched, _broadened = await searcher._find_torrents(f"{artist} {album}", "Music", broaden=False)
        except Exception as ex:
            logger.warning("[MusicDiscovery] Search for %s - %s failed: %s", artist, album, type(ex).__name__)
            return None

        return discovery.best_release(artist, album, list(results), max_bytes)

    @staticmethod
    async def _hashes() -> set[str]:
        service = QBittorrentService()

        try:
            return {str(t.get("hash", "")).lower() for t in await service.get_torrents()}
        except Exception as ex:
            logger.warning("[MusicDiscovery] qBittorrent's list is not available: %s", type(ex).__name__)
            return set()
        finally:
            await service.close()

    @staticmethod
    async def _add(result: dict) -> str | None:
        url = await magnet_of(result)

        if not url:
            logger.warning("[MusicDiscovery] No magnet link for '%s'.", str(result.get("title") or "")[:80])
            return None

        service = QBittorrentService()

        try:
            added = await service.add_torrent(magnet_url=url, category="Music")
        except Exception as ex:
            logger.warning("[MusicDiscovery] Adding to qBittorrent failed: %s", type(ex).__name__)
            return None
        finally:
            await service.close()

        if added:
            remember(added, settings.DISCORD_USER_ID)

            # A background job: no "started" and "completed" messages for it.
            if os.getenv("MUSIC_QUIET_DOWNLOADS", "true").strip().lower() not in {"0", "false", "no", "off"}:
                quiet(added)

        return added

    async def _report(self, outcome: dict) -> None:
        picks = outcome["added"] or outcome["would"]

        if not picks:
            return

        dry = not outcome["added"]
        lines = []

        for pick in picks:
            because = ", ".join(escape_markdown(b) for b in pick["because"])
            lines.append(
                f"• **{escape_markdown(pick['artist'])}** — {escape_markdown(pick['album'])}\n"
                f"  {escape_markdown(pick['release'])} · {format_bytes(pick['size'])} · because you play {because}"
            )

        await self.notification_service.info(
            title="Music Picks (preview, nothing downloaded)" if dry else "New Music Picked",
            description=(
                "\n".join(lines)
                + ("\n\nMUSIC_DISCOVERY=true downloads picks like these." if dry else "")
            )[:4000],
        )
