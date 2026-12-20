"""
Reads a ListenBrainz profile and its similar artists (https://listenbrainz.org).

.env:
    LISTENBRAINZ_USER                the ListenBrainz user whose listening is read
    LISTENBRAINZ_TOKEN               that user's token (listenbrainz.org/settings); the
                                     popularity endpoint refuses requests without one
    LISTENBRAINZ_SIMILAR_ALGORITHM   optional, the similarity dataset; the default is
                                     the one the ListenBrainz website uses

Three read calls:
    GET api.listenbrainz.org/1/stats/user/<user>/artists?range=&count=
        {"payload": {"artists": [{"artist_name", "artist_mbid"?, "listen_count"}]}},
        HTTP 204 and an empty body when no statistics exist yet.
    GET labs.api.listenbrainz.org/similar-artists/json?artist_mbids=&algorithm=
        a list of {"artist_mbid", "name", "score"}.
    GET api.listenbrainz.org/1/popularity/top-release-groups-for-artist/<artist_mbid>
        a list of {"release_group": {"name", "type"}, "total_listen_count"}.

The shapes are taken from the ListenBrainz server source, not from a live
answer: the labs service has no published schema and its dataset names change
over time, so the reader is tolerant and an unknown dataset gives an empty
list, not an error.

No Discord code in here: errors are ListenBrainzError with a message that is
fit to show to a person, never with the token in it.
"""

import asyncio

import aiohttp

from utils.logger import logger
from utils import env


class ListenBrainzError(Exception):
    """A request failed; the message is suitable for showing in Discord."""


class ListenBrainzTransient(ListenBrainzError):
    """A failure that comes and goes: the same request is answered normally a moment later."""


class ListenBrainzChallenge(ListenBrainzTransient):
    """ListenBrainz answered with a browser-check web page instead of data."""


# How ListenBrainz marks its own playlists (JSPF extensions) and which one is Daily Jams.
JSPF_PLAYLIST = "https://musicbrainz.org/doc/jspf#playlist"
JSPF_TRACK = "https://musicbrainz.org/doc/jspf#track"
DAILY_JAMS = "daily-jams"


def items(value) -> list[dict]:
    """A list from what ListenBrainz gave: a list, an object holding one, or nothing."""
    if isinstance(value, dict):
        for key in ("data", "payload", "artists", "results"):
            if isinstance(value.get(key), list):
                value = value[key]
                break

    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def number(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class ListenBrainzService:
    API = "https://api.listenbrainz.org/1"
    LABS = "https://labs.api.listenbrainz.org"
    ALGORITHM = "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"

    # The stats endpoint gives at most 1000 rows a request.
    PAGE = 1000

    # Be gentle: these are shared, volunteer-run servers.
    PAUSE = 0.5

    # MetaBrainz asks clients to identify themselves. Without a User-Agent the
    # API answered with a "Verifying your browser" web page instead of data.
    USER_AGENT = "Aegis-Bot/1.0 (self-hosted Discord bot; https://github.com/GuyliandeJong/Aegis-Bot)"

    # The browser check and the gateway errors (502, 503, 504) come and go:
    # the same request is answered with data a moment later. A request that
    # gets one is tried again after these waits (seconds); when the last try
    # fails too, the error is raised.
    RETRY_WAITS = (5, 20)

    def __init__(self) -> None:
        self.user = env.text("LISTENBRAINZ_USER")
        self.token = env.text("LISTENBRAINZ_TOKEN")
        self.algorithm = env.text("LISTENBRAINZ_SIMILAR_ALGORITHM") or self.ALGORITHM

    @property
    def configured(self) -> bool:
        return bool(self.user and self.token)

    async def _get(self, url: str, **params):
        """The decoded JSON of a GET, or None for HTTP 204."""
        if self.PAUSE:
            await asyncio.sleep(self.PAUSE)

        for wait in self.RETRY_WAITS:
            try:
                return await self._request(url, **params)
            except ListenBrainzTransient:
                logger.warning("[ListenBrainz] Trying again in %s s.", wait)
                await asyncio.sleep(wait)

        return await self._request(url, **params)

    async def _request(self, url: str, **params):
        """One GET: the decoded JSON, or None for HTTP 204."""

        headers = {
            "Accept": "application/json",
            "Authorization": f"Token {self.token}",
            "User-Agent": self.USER_AGENT,
        }

        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
                async with session.get(url, params=params, headers=headers) as response:
                    if response.status == 204:
                        return None

                    if response.status == 401:
                        raise ListenBrainzError("ListenBrainz refused the token (LISTENBRAINZ_TOKEN).")

                    if response.status == 404:
                        raise ListenBrainzError("ListenBrainz does not know that user or artist.")

                    if response.status == 429:
                        raise ListenBrainzError("ListenBrainz is rate limiting requests; try again later.")

                    if response.status in (502, 503, 504):
                        logger.warning(
                            "[ListenBrainz] HTTP %s for %s %s.", response.status, response.url.host, response.url.path,
                        )
                        raise ListenBrainzTransient(f"ListenBrainz answered HTTP {response.status}.")

                    if response.status != 200:
                        raise ListenBrainzError(f"ListenBrainz answered HTTP {response.status}.")

                    if "html" in (response.content_type or "").lower():
                        # Which call was challenged, for the log (never the token).
                        logger.warning(
                            "[ListenBrainz] A browser check came back for %s %s (HTTP %s).",
                            response.url.host, response.url.path, response.status,
                        )
                        raise ListenBrainzChallenge(
                            "ListenBrainz answered with a web page (a browser check) instead of data. "
                            "It may be blocking this server's address; try again later."
                        )

                    try:
                        return await response.json(content_type=None)
                    except ValueError as ex:
                        raise ListenBrainzError("ListenBrainz sent an answer that is not JSON.") from ex
        except ListenBrainzError:
            raise
        except TimeoutError as ex:
            raise ListenBrainzError("ListenBrainz did not answer in time.") from ex
        except aiohttp.ClientConnectionError as ex:
            raise ListenBrainzError("ListenBrainz could not be reached.") from ex
        except aiohttp.ClientError as ex:
            raise ListenBrainzError(f"ListenBrainz did not answer properly ({type(ex).__name__}).") from ex

    async def top_artists(self, period: str = "quarter", limit: int = 50) -> list[dict]:
        """
        [{"name", "plays", "mbid"}], most played first; "mbid" is "" when
        ListenBrainz could not match the artist. period: this_week, this_month,
        this_year (the current ones), week, month, quarter, half_yearly, year
        (the last finished one: "quarter" is the last quarter, so a new
        account has nothing there) or all_time.
        """
        found: list[dict] = []

        while len(found) < limit:
            want = min(self.PAGE, limit - len(found))
            data = await self._get(
                f"{self.API}/stats/user/{self.user}/artists", range=period, count=want, offset=len(found)
            )
            payload = data.get("payload") if isinstance(data, dict) else None
            page = items((payload or {}).get("artists"))

            found += [
                {
                    "name": str(a.get("artist_name") or ""),
                    "plays": int(number(a.get("listen_count"))),
                    "mbid": str(a.get("artist_mbid") or ""),
                }
                for a in page
                if a.get("artist_name")
            ]

            if len(page) < want:
                break

        return found[:limit]

    async def recent_artists(self, listens: int = 200) -> list[dict]:
        """
        The artists of your latest listens, as [{"name", "plays", "mbid"}]
        with the most played first. Unlike the statistics this works at
        once for a new account; "mbid" is "" for an artist ListenBrainz
        could not match.
        """
        data = await self._get(f"{self.API}/user/{self.user}/listens", count=max(1, min(listens, 1000)))
        payload = data.get("payload") if isinstance(data, dict) else None
        counts: dict[str, dict] = {}

        for listen in items((payload or {}).get("listens")):
            meta = listen.get("track_metadata") if isinstance(listen.get("track_metadata"), dict) else {}
            name = str(meta.get("artist_name") or "").strip()

            if not name:
                continue

            mapping = meta.get("mbid_mapping") if isinstance(meta.get("mbid_mapping"), dict) else {}
            ids = mapping.get("artist_mbids") if isinstance(mapping.get("artist_mbids"), list) else []
            entry = counts.setdefault(name.casefold(), {"name": name, "plays": 0, "mbid": ""})
            entry["plays"] += 1
            entry["mbid"] = entry["mbid"] or (str(ids[0]) if ids else "")

        return sorted(counts.values(), key=lambda a: -a["plays"])

    async def similar(self, mbid: str, limit: int = 25) -> list[dict]:
        """[{"name", "mbid", "match"}] (match 0 to 1, by the best score), the most similar first."""
        data = await self._get(f"{self.LABS}/similar-artists/json", artist_mbids=mbid, algorithm=self.algorithm)
        rows = [
            {"name": str(a.get("name") or ""), "mbid": str(a.get("artist_mbid") or ""), "score": number(a.get("score"))}
            for a in items(data)
            if a.get("name") and str(a.get("artist_mbid") or "") != mbid
        ]
        best = max((r["score"] for r in rows), default=0.0) or 1.0

        return [
            {"name": r["name"], "mbid": r["mbid"], "match": r["score"] / best}
            for r in sorted(rows, key=lambda r: -r["score"])[:limit]
        ]

    async def top_albums(self, mbid: str, limit: int = 6) -> list[str]:
        """The names of the albums listened to most, most first. Singles, EPs and the like are left out."""
        data = await self._get(f"{self.API}/popularity/top-release-groups-for-artist/{mbid}")
        rows = []

        for entry in items(data):
            group = entry.get("release_group") if isinstance(entry.get("release_group"), dict) else {}
            name = str(group.get("name") or "")
            kind = str(group.get("type") or "Album")

            if name and kind.lower() == "album":
                rows.append((number(entry.get("total_listen_count")), name))

        return [name for _, name in sorted(rows, key=lambda r: -r[0])][:limit]

    async def daily_jams(self) -> list[dict]:
        """
        The tracks of the newest "Daily Jams" playlist ListenBrainz made for
        you, in order, as [{"title", "artist", "album", "artist_mbids"}].
        [] when there is none yet: ListenBrainz needs some listening first.
        """
        data = await self._get(f"{self.API}/user/{self.user}/playlists/createdfor", count=25)
        newest, newest_date = "", ""

        for entry in items((data or {}).get("playlists") if isinstance(data, dict) else None):
            playlist = entry.get("playlist") if isinstance(entry.get("playlist"), dict) else {}
            extension = (playlist.get("extension") or {}).get(JSPF_PLAYLIST) or {}
            metadata = extension.get("additional_metadata") if isinstance(extension.get("additional_metadata"), dict) else {}
            algorithm = metadata.get("algorithm_metadata") if isinstance(metadata.get("algorithm_metadata"), dict) else {}
            mbid = str(playlist.get("identifier") or "").rstrip("/").rsplit("/", 1)[-1]
            date = str(playlist.get("date") or "")

            if algorithm.get("source_patch") == DAILY_JAMS and mbid and date >= newest_date:
                newest, newest_date = mbid, date

        if not newest:
            return []

        data = await self._get(f"{self.API}/playlist/{newest}")
        playlist = (data or {}).get("playlist") if isinstance(data, dict) else None
        tracks = []

        for track in items((playlist or {}).get("track")):
            extension = (track.get("extension") or {}).get(JSPF_TRACK) or {}
            artists = extension.get("artist_identifiers") if isinstance(extension.get("artist_identifiers"), list) else []
            tracks.append({
                "title": str(track.get("title") or ""),
                "artist": str(track.get("creator") or ""),
                "album": str(track.get("album") or ""),
                "artist_mbids": [str(a).rstrip("/").rsplit("/", 1)[-1].lower() for a in artists if a],
            })

        return [t for t in tracks if t["title"] and t["artist"]]
