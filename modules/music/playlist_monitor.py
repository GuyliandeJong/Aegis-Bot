"""Every night, rebuild a few daily mixes in Jellyfin from your listening."""

import json
import random
import time
from datetime import datetime, timedelta, timezone

from config.paths import DATA_DIR
from core.base_monitor import BaseMonitor
from modules.jellyfin.jellyfin_service import JellyfinDownloadError, JellyfinService
from modules.music import playlists
from modules.music.progress import Progress, say
from modules.music.discovery_monitor import DiscoveryMonitor
from modules.music.listenbrainz_service import ListenBrainzError, ListenBrainzService
from utils.logger import logger
from utils import env


class PlaylistMonitor(BaseMonitor):
    """
    Keeps three playlists in the primary Jellyfin library, owned by
    JELLYFIN_1_USER, and replaces their tracks once a night. Only tracks
    you own are used.

        Daily Mix - Your Artists   the artists in your latest listens
        Daily Mix - Similar        artists like them that you own
        Daily Mix - Rediscover     artists you played most over the years
                                   but not lately

    The listening is read from ListenBrainz. Artists you played in
    Jellyfin that ListenBrainz does not list fill the places it leaves.

    The playlists are created once and then refilled, so a playlist
    pinned in an app stays pinned. Nothing else in Jellyfin is touched.

    .env:
        LISTENBRAINZ_USER, LISTENBRAINZ_TOKEN   where the listening is read
        JELLYFIN_1_URL, _API_KEY, _USER         the library and who owns the playlists
        MUSIC_PLAYLISTS         true or false (default false)
        MUSIC_PLAYLISTS_HOUR    hour of the night to run, 0 to 23 (default 4)
        MUSIC_PLAYLISTS_SIZE    tracks per mix, 10 to 100 (default 30)
        MUSIC_PLAYLISTS_DOWNLOAD
                                true: also download an album for artists the
                                mixes want and the library lacks (default false)
        MUSIC_PLAYLISTS_DOWNLOAD_ALBUMS
                                most albums per night, 1 to 5 (default 2); the
                                weekly limits of the discovery apply as well
        MUSIC_PLAYLISTS_DAILY_JAMS
                                true: also copy ListenBrainz's own "Daily Jams"
                                playlist, with the tracks you own (default true)
    """

    # Posts in TORRENT_CHANNEL_ID when that is set.
    channel_area = "torrents"

    STATE_FILE = DATA_DIR / "music_playlists_state.json"

    INTERVAL = 900
    TIMEOUT = 1800

    # Artists looked at per mix, and the listens read.
    SEEDS = 15
    SIMILAR_SEEDS = 5
    LISTENS = 200

    # Tracks read from Jellyfin's own play counts, and how many days back
    # one counts as played lately.
    PLAYED_LATEST = 200
    PLAYED_MOST = 1000
    LATELY_DAYS = 30

    # How long to wait after a run that could not finish.
    RETRY = 3600

    # Random tracks read per artist, to have enough that were not in the
    # mix last night.
    CHOICE = 100

    # Library tracks read per artist to find the Daily Jams tracks among.
    ARTIST_TRACKS = 1000

    def __init__(self, notification_service=None):
        self.notification_service = notification_service
        self.state = {"day": "", "next": 0, "ids": {}, "last": {}}
        self.load_state()

    def load_state(self):
        try:
            if self.STATE_FILE.exists():
                data = json.loads(self.STATE_FILE.read_text())

                if isinstance(data, dict):
                    self.state.update(data)
        except Exception as ex:
            logger.error("[MusicPlaylists] Failed to load state: %s", ex)

    def save_state(self):
        try:
            self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state, indent=4))
            temporary.replace(self.STATE_FILE)
        except Exception as ex:
            logger.error("[MusicPlaylists] Failed to save state: %s", ex)

    @staticmethod
    def enabled() -> bool:
        return env.flag("MUSIC_PLAYLISTS", False)

    @staticmethod
    def downloads() -> bool:
        return env.flag("MUSIC_PLAYLISTS_DOWNLOAD", False)

    @staticmethod
    def jams() -> bool:
        return env.flag("MUSIC_PLAYLISTS_DAILY_JAMS", True)

    @staticmethod
    def _now() -> datetime:
        return datetime.now()

    async def check(self):
        # `/music mixes` keeps its own copy of the state.
        self.load_state()

        if not self.enabled() or not ListenBrainzService().configured:
            return

        now = self._now()

        if self.state.get("day") == now.date().isoformat():
            return

        if now.hour < env.number("MUSIC_PLAYLISTS_HOUR", 4, 0, 23):
            return

        if time.time() < float(self.state.get("next") or 0):
            return

        await self.run()

    async def run(self, progress: Progress = None) -> dict:
        """
        Rebuild the mixes now. Returns {"note": why nothing was done or "",
        "mixes": {key: {"name", "tracks", "artists", "note"}}}.
        """
        self.load_state()
        outcome = {"note": "", "mixes": {}, "downloads": [], "download_note": ""}
        service = JellyfinService()

        try:
            await self._build(service, outcome, progress)
        except (ListenBrainzError, JellyfinDownloadError) as ex:
            outcome["note"] = str(ex)
            logger.warning("[MusicPlaylists] %s", ex)
            self.state["next"] = time.time() + self.RETRY
        except Exception as ex:
            outcome["note"] = f"Something went wrong ({type(ex).__name__})."
            logger.exception("[MusicPlaylists] The run failed: %s", ex)
            self.state["next"] = time.time() + self.RETRY
        finally:
            await service.close()

        # A night with a playlist that could not be written is tried again
        # in an hour, not tomorrow.
        if outcome["note"] or any(mix.get("failed") for mix in outcome["mixes"].values()):
            self.state["next"] = time.time() + self.RETRY
        else:
            self.state["day"] = self._now().date().isoformat()
            self.state["next"] = 0

        self.state["last"] = outcome["mixes"]
        self.save_state()

        return outcome

    async def _build(self, service: JellyfinService, outcome: dict, progress: Progress = None) -> None:
        primary = service.primary_server()

        if primary is None:
            outcome["note"] = "Jellyfin is not set up (JELLYFIN_1_URL and JELLYFIN_1_API_KEY)."
            return

        if not primary.user:
            outcome["note"] = "JELLYFIN_1_USER is not set: the playlists belong to that Jellyfin user."
            return

        await say(progress, f"Reading the music library of {primary.name}…")
        user_id = await service.find_user_id(primary.name, primary.user)

        if not user_id:
            outcome["note"] = f"{primary.name} has no user called {primary.user}."
            return

        library = playlists.Library(await service.list_artists(primary.name))

        if not library.by_name:
            outcome["note"] = f"{primary.name} lists no music artists."
            return

        lb = ListenBrainzService()
        await say(progress, "Reading your latest listens from ListenBrainz…")
        recent = await lb.recent_artists(self.LISTENS)
        mine = playlists.seeds(recent, self.SEEDS)
        await say(progress, f"Reading what you played in {primary.name}…")
        lately, older = await self._played(service, primary.name, user_id, library)
        extra = playlists.added_artists(mine, lately, library, self.SEEDS)
        mine = mine + extra

        if not mine:
            outcome["note"] = f"Neither ListenBrainz nor {primary.name} has recent listens to build the mixes from."
            return

        known = {playlists.normalise(a["name"]) for a in mine}
        await say(progress, "Finding artists similar to the ones you play…")
        similar = await self._similar(lb, mine, known)
        await say(progress, "Reading your all-time statistics from ListenBrainz…")
        rediscover = await self._rediscover(lb, known, older, library)
        wanted = {"favourites": mine, "similar": similar, "rediscover": rediscover}
        size = env.number("MUSIC_PLAYLISTS_SIZE", 30, 10, 100)

        wanted_not_owned: list[dict] = []

        for number, (key, name) in enumerate(playlists.NAMES.items(), 1):
            await say(progress, f"Building {name} ({number} of {len(playlists.NAMES)})…")
            artists = playlists.owned(wanted[key], library)
            lacking = playlists.missing(wanted[key], library)
            mix = {"name": name, "tracks": 0, "artists": [], "missing": [a["name"] for a in lacking[:5]], "note": ""}
            outcome["mixes"][key] = mix

            for entry in lacking:
                wanted_not_owned.append({**entry, "because": entry.get("because") or [entry["name"]]})

            if not wanted[key]:
                mix["note"] = self._nothing(key, mine)
                continue

            if not artists:
                mix["note"] = "none of the artists is in the library"
                continue

            try:
                playlist = await self._current(service, primary.name, user_id, key, name)
            except JellyfinDownloadError as ex:
                mix["note"] = str(ex)
                mix["failed"] = True
                continue

            before = {item for item, _entry in playlist[1] or []}
            pools, used = [], []

            artists = artists[: self.SEEDS]
            per_artist = playlists.per_artist_for(len(artists), size)

            for artist in artists:
                tracks = await service.artist_tracks(primary.name, artist["Id"], user_id, self.CHOICE)

                if tracks:
                    pools.append(playlists.fresh_first(tracks, before))
                    used.append(str(artist.get("Name") or ""))

            chosen = playlists.interleave(pools, size, per_artist)
            mix["tracks"] = len(chosen)
            mix["artists"] = used[:5]

            if len(chosen) < playlists.MINIMUM:
                mix["note"] = f"only {len(chosen)} tracks found; the playlist was left as it was"
                continue

            try:
                mix["note"] = await self._write(service, primary.name, user_id, key, name, [t["Id"] for t in chosen], playlist)
            except JellyfinDownloadError as ex:
                mix["note"] = str(ex)
                mix["failed"] = True

        if self.jams():
            await self._jams(service, lb, primary.name, user_id, library, outcome, progress)

        if not self.downloads():
            logger.info("[MusicPlaylists] The mix downloads are off (MUSIC_PLAYLISTS_DOWNLOAD).")
        elif not wanted_not_owned:
            logger.info("[MusicPlaylists] The mix downloads are on, but no artist the mixes want is missing from the library.")
        else:
            await say(progress, f"Looking for albums of the {len(wanted_not_owned)} artists you play and do not own…")
            await self._download(wanted_not_owned, outcome, progress)

    async def _download(self, wanted: list[dict], outcome: dict, progress: Progress = None) -> None:
        """
        Download an album for the artists the mixes want and the library
        lacks: the ones you play first, then the similar ones. Never fails
        the night; the mixes are already written.
        """
        seen, candidates = set(), []

        for entry in wanted:
            key = playlists.normalise(entry["name"])

            if key not in seen:
                seen.add(key)
                candidates.append(entry)

        per_night = env.number("MUSIC_PLAYLISTS_DOWNLOAD_ALBUMS", 2, 1, 5)

        try:
            result = await DiscoveryMonitor(self.notification_service).fetch(candidates[:15], per_night, progress)
        except Exception as ex:
            logger.exception("[MusicPlaylists] The downloads failed: %s", ex)
            outcome["download_note"] = f"The downloads failed ({type(ex).__name__})."
            return

        outcome["downloads"] = [{"artist": p["artist"], "album": p["album"], "release": p["release"]} for p in result["added"]]
        outcome["download_note"] = result["note"]
        logger.info(
            "[MusicPlaylists] Mix downloads: %d artists wanted, %d album(s) started%s.",
            len(candidates[:15]), len(result["added"]), f" ({result['note']})" if result["note"] else "",
        )

    @staticmethod
    def _nothing(key: str, mine: list[dict]) -> str:
        """Why a mix has no artists to choose from."""
        if key == "similar" and not any(a.get("mbid") for a in mine):
            return "none of the artists you play has a MusicBrainz id to find similar ones with"

        if key == "similar":
            return "ListenBrainz has no artists for this mix yet"

        return "you have no artists you played before but not lately yet"

    async def _played(
        self, service: JellyfinService, server: str, user_id: str, library: playlists.Library
    ) -> tuple[list[dict], list[dict]]:
        """The artists played in Jellyfin lately, and those played before that but not lately."""
        since = (datetime.now(timezone.utc) - timedelta(days=self.LATELY_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
        latest = await service.played_tracks(server, user_id, "DatePlayed", self.PLAYED_LATEST)
        most = await service.played_tracks(server, user_id, "PlayCount", self.PLAYED_MOST)
        lately = playlists.played_artists(playlists.played_since(latest, since), library)
        recent = {a["name"] for a in lately + playlists.played_artists(playlists.played_since(most, since), library)}
        older = [a for a in playlists.played_artists(most, library, lifetime=True) if a["name"] not in recent]
        logger.info("[MusicPlaylists] Played in Jellyfin: %d artists lately, %d before that.", len(lately), len(older))

        return lately, older

    async def _similar(self, lb: ListenBrainzService, mine: list[dict], known: set[str]) -> list[dict]:
        seeds = [a for a in mine if a.get("mbid")][: self.SIMILAR_SEEDS]
        rows = {}

        for seed in seeds:
            try:
                rows[seed["name"]] = await lb.similar(seed["mbid"], 25)
            except ListenBrainzError as ex:
                logger.warning("[MusicPlaylists] %s", ex)

        weights = {s["name"]: float(s["plays"]) for s in seeds}

        return playlists.similar_wanted(rows, weights, known)

    async def _rediscover(
        self, lb: ListenBrainzService, known: set[str], older: list[dict], library: playlists.Library
    ) -> list[dict]:
        """Artists of the years but not of late: ListenBrainz's, then those only Jellyfin has plays of."""
        try:
            years = await lb.top_artists("all_time", 100)
        except ListenBrainzError as ex:
            logger.warning("[MusicPlaylists] %s", ex)
            years = []

        old = [a for a in years if playlists.normalise(a["name"]) not in known]
        more = [a for a in older if playlists.normalise(a["name"]) not in known]
        old += playlists.added_artists(old, more, library, self.SEEDS)
        random.shuffle(old)

        return old

    async def _jams(
        self,
        service: JellyfinService,
        lb: ListenBrainzService,
        server: str,
        user_id: str,
        library: playlists.Library,
        outcome: dict,
        progress: Progress = None,
    ) -> None:
        """Copy the newest Daily Jams from ListenBrainz into Jellyfin, with the tracks the library has."""
        key, name = playlists.JAMS
        mix = {"name": name, "tracks": 0, "artists": [], "missing": [], "note": ""}
        outcome["mixes"][key] = mix
        await say(progress, f"Copying {name} from ListenBrainz…")

        try:
            tracks = await lb.daily_jams()
        except ListenBrainzError as ex:
            mix["note"] = str(ex)
            mix["failed"] = True
            return

        if not tracks:
            mix["note"] = "ListenBrainz has not made a Daily Jams playlist for you yet"
            return

        pools: dict[str, list[dict]] = {}
        names: list[str] = []
        missing: list[str] = []

        for track in tracks:
            artists = playlists.credited(track, library)

            if not artists and track["artist"] not in missing:
                missing.append(track["artist"])

            for artist in artists:
                artist_id = str(artist.get("Id") or "")

                if artist_id and artist_id not in pools:
                    pools[artist_id] = await service.artist_tracks(server, artist_id, user_id, self.ARTIST_TRACKS)
                    names.append(str(artist.get("Name") or ""))

        ids, lacking = playlists.match_jams(tracks, library, pools)
        mix["tracks"] = len(ids)
        mix["artists"] = names[:5]
        mix["missing"] = missing[:5]
        logger.info("[MusicPlaylists] Daily Jams: %s of %s tracks in the library.", len(ids), len(tracks))

        if len(ids) < playlists.MINIMUM:
            mix["note"] = f"only {len(ids)} of its {len(tracks)} tracks are in your library; the playlist was left as it was"
            return

        try:
            playlist = await self._current(service, server, user_id, key, name)
            mix["note"] = await self._write(service, server, user_id, key, name, ids, playlist)
        except JellyfinDownloadError as ex:
            mix["note"] = str(ex)
            mix["failed"] = True
            return

        if lacking:
            mix["note"] += f"; {lacking} of its {len(tracks)} tracks are not in your library"

    async def _current(self, service, server: str, user_id: str, key: str, name: str) -> tuple[str, list | None]:
        """The playlist's id and entries; the entries are None when there is no such playlist yet."""
        playlist_id = str(self.state["ids"].get(key) or "")
        entries = await service.playlist_entries(server, user_id, playlist_id) if playlist_id else None

        # The id is gone (or was never stored): look for the playlist by its
        # name before making another one.
        if entries is None:
            playlist_id = await service.find_playlist(server, user_id, name) or ""
            entries = await service.playlist_entries(server, user_id, playlist_id) if playlist_id else None

        return playlist_id, entries

    async def _write(
        self, service, server: str, user_id: str, key: str, name: str, ids: list[str], playlist: tuple[str, list | None]
    ) -> str:
        """Fill the playlist, creating it the first time. Returns what was done; raises when it could not be."""
        playlist_id, entries = playlist

        if entries is None:
            created = await service.create_playlist(server, user_id, name, ids)

            if not created:
                raise JellyfinDownloadError("the playlist could not be created")

            self.state["ids"][key] = created
            logger.info("[MusicPlaylists] %s: created with %d tracks.", name, len(ids))
            return "created"

        self.state["ids"][key] = playlist_id

        if not await service.replace_playlist(server, user_id, playlist_id, ids, entries):
            raise JellyfinDownloadError("the playlist could not be updated")

        new = len(set(ids) - {item for item, _entry in entries})
        logger.info("[MusicPlaylists] %s: %d tracks, %d of them new since the last run.", name, len(ids), new)

        # Only the picture: the tracks are right without it.
        if new and not await service.rebuild_cover(server, playlist_id):
            logger.warning("[MusicPlaylists] Jellyfin did not rebuild the cover of %s.", name)

        return f"updated, {new} new"
