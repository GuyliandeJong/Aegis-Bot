"""
Reads a Last.fm profile and its similar artists through the Last.fm API
(https://www.last.fm/api).

.env:
    LASTFM_API_KEY  a free API key (https://www.last.fm/api/account/create)
    LASTFM_USER     the Last.fm user whose listening is read; the profile
                    must be public, since no login is used

Only read methods are used, none needs a login: user.getTopArtists,
artist.getSimilar and artist.getTopAlbums. The answers are JSON with
the list under one key ("topartists" > "artist", "similarartists" >
"artist", "topalbums" > "album"); an error is {"error": code, "message":
text}. The API terms allow non-commercial use, which covers a bot for
your own server.

No Discord code in here: errors are LastFmError with a message that is
fit to show to a person, never with the API key in it.
"""

import asyncio
import os

import aiohttp


class LastFmError(Exception):
    """A request failed; the message is suitable for showing in Discord."""


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def items(value) -> list[dict]:
    """A list from what Last.fm gave: a list, one object, or nothing."""
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]

    return [value] if isinstance(value, dict) else []


def number(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class LastFmService:
    BASE = "https://ws.audioscrobbler.com/2.0/"

    # Last.fm asks for no more than a few requests a second.
    PAUSE = 0.3

    def __init__(self) -> None:
        self.key = _env("LASTFM_API_KEY")
        self.user = _env("LASTFM_USER")

    @property
    def configured(self) -> bool:
        return bool(self.key and self.user)

    async def _call(self, method: str, **params) -> dict:
        query = {"method": method, "api_key": self.key, "format": "json", **params}

        if self.PAUSE:
            await asyncio.sleep(self.PAUSE)

        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.get(self.BASE, params=query, headers={"Accept": "application/json"}) as response:
                    try:
                        data = await response.json(content_type=None)
                    except ValueError:
                        data = None

                    if isinstance(data, dict) and "error" in data:
                        raise LastFmError(f"Last.fm said: {str(data.get('message') or data['error'])[:120]}")

                    if response.status != 200 or not isinstance(data, dict):
                        raise LastFmError(f"Last.fm answered HTTP {response.status}.")

                    return data
        except LastFmError:
            raise
        except TimeoutError as ex:
            raise LastFmError("Last.fm did not answer in time.") from ex
        except aiohttp.ClientConnectionError as ex:
            raise LastFmError("Last.fm could not be reached.") from ex
        except aiohttp.ClientError as ex:
            # The class only: the message of an aiohttp error holds the URL, and the key is in it.
            raise LastFmError(f"Last.fm did not answer properly ({type(ex).__name__}).") from ex

    async def top_artists(self, period: str = "3month", limit: int = 50) -> list[dict]:
        """[{"name", "plays"}], most played first. period: 7day, 1month, 3month, 6month, 12month, overall."""
        data = await self._call("user.gettopartists", user=self.user, period=period, limit=limit)

        return [
            {"name": str(a.get("name") or ""), "plays": int(number(a.get("playcount")))}
            for a in items((data.get("topartists") or {}).get("artist"))
            if a.get("name")
        ]

    async def similar(self, artist: str, limit: int = 25) -> list[dict]:
        """[{"name", "match"}] (match 0 to 1), the most similar first."""
        data = await self._call("artist.getsimilar", artist=artist, limit=limit, autocorrect=1)

        return [
            {"name": str(a.get("name") or ""), "match": number(a.get("match"))}
            for a in items((data.get("similarartists") or {}).get("artist"))
            if a.get("name")
        ]

    async def top_albums(self, artist: str, limit: int = 6) -> list[str]:
        """The names of the albums most listened to, most first."""
        data = await self._call("artist.gettopalbums", artist=artist, limit=limit, autocorrect=1)

        return [
            str(a["name"])
            for a in items((data.get("topalbums") or {}).get("album"))
            if a.get("name") and str(a["name"]).lower() != "(null)"
        ]
