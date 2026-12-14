"""
Talks to a GameVault server (https://gamevau.lt) through its REST API.

.env:
    GAMEVAULT_URL      address of the server as the bot reaches it, for
                       example http://gamevault-backend:8080
    GAMEVAULT_API_KEY  the API key of a GameVault user, sent as
                       X-Api-Key. The server must have
                       AUTH_API_KEY_ENABLED=true. A user with the Guest
                       role can read the library; re-indexing needs an
                       Administrator.

The API is that of GameVault backend 17.x (Phalcode/gamevault-backend,
src/modules/games/games.controller.ts and src/modules/status). The
fields used here (id, title, version, size, created_at) are present in
older servers too, so the lists do not depend on the newer per-version
data.

No Discord code in here: errors are GameVaultError with a message that
is fit to show to a person.
"""

import json
import os
from datetime import datetime, timezone

import aiohttp


class GameVaultError(Exception):
    """A request failed; the message is suitable for showing in Discord."""


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def parse_time(value) -> datetime | None:
    """An ISO time from the API as an aware datetime, or None."""
    if not isinstance(value, str):
        return None

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None

    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def game_summary(raw: dict) -> dict:
    """One game as the bot uses it; missing fields become empty values."""
    try:
        size = int(raw.get("size") or 0)
    except (TypeError, ValueError):
        size = 0

    metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}

    return {
        "id": raw.get("id"),
        "title": str(metadata.get("title") or raw.get("title") or "Unknown game"),
        "version": str(raw.get("version") or ""),
        "size": size,
        "added": parse_time(raw.get("created_at")),
        "early_access": bool(raw.get("early_access")),
    }


class GameVaultService:
    """Read the game library of a GameVault server and ask it to re-index."""

    # A re-index of a large library takes a while.
    REINDEX_TIMEOUT = 300

    def __init__(self) -> None:
        self.url = _env("GAMEVAULT_URL").rstrip("/")
        self.api_key = _env("GAMEVAULT_API_KEY")

    @property
    def configured(self) -> bool:
        return bool(self.url and self.api_key)

    async def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        *,
        auth: bool = True,
        timeout: int = 15,
    ):
        headers = {"Accept": "application/json"}

        if auth:
            headers["X-Api-Key"] = self.api_key

        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as session:
                async with session.request(
                    method,
                    f"{self.url}/api{path}",
                    params=params,
                    headers=headers,
                ) as response:
                    if response.status == 401:
                        raise GameVaultError(
                            "GameVault refused the API key. The server needs "
                            "AUTH_API_KEY_ENABLED=true and the key is the one "
                            "shown in the user's profile."
                        )

                    if response.status == 403:
                        raise GameVaultError(
                            "The user behind the API key may not do that. "
                            "Re-indexing needs an administrator."
                        )

                    if response.status != 200:
                        raise GameVaultError(
                            f"GameVault answered HTTP {response.status}."
                        )

                    # Some answers (a finished re-index) have no body.
                    text = await response.text()
                    return json.loads(text) if text.strip() else None
        except GameVaultError:
            raise
        except TimeoutError as ex:
            raise GameVaultError(
                f"GameVault did not answer within {timeout} "
                f"second{'' if timeout == 1 else 's'}."
            ) from ex
        except aiohttp.ClientConnectionError as ex:
            raise GameVaultError(
                "GameVault could not be reached. Check GAMEVAULT_URL and "
                "that the bot's container can connect to it."
            ) from ex
        except (aiohttp.ClientError, ValueError) as ex:
            raise GameVaultError(
                f"GameVault did not answer properly ({type(ex).__name__})."
            ) from ex

    async def status(self) -> dict:
        """The server's status and version; needs no key."""
        data = await self._request("GET", "/status", auth=False)

        if not isinstance(data, dict):
            raise GameVaultError("GameVault gave an unexpected answer.")

        return data

    async def _games(self, params: dict) -> tuple[list[dict], int]:
        data = await self._request("GET", "/games", params)

        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise GameVaultError("GameVault gave an unexpected answer.")

        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        games = [game_summary(g) for g in data["data"] if isinstance(g, dict)]

        try:
            total = int(meta.get("totalItems", len(games)))
        except (TypeError, ValueError):
            total = len(games)

        return games, total

    async def library(self) -> list[dict]:
        """Every game as the server returns it (up to 5000)."""
        data = await self._request("GET", "/games", {"limit": "5000"})

        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise GameVaultError("GameVault gave an unexpected answer.")

        return [game for game in data["data"] if isinstance(game, dict)]

    async def progresses(self) -> list[dict]:
        """
        Everyone's play states as {"user": name, "game_id": id,
        "state": "PLAYING", "minutes": total playtime in minutes} (GameVault:
        UNPLAYED, INFINITE, PLAYING, COMPLETED, ABORTED_TEMPORARY,
        ABORTED_PERMANENT).
        """
        data = await self._request("GET", "/progresses", {"limit": "5000"})

        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise GameVaultError("GameVault gave an unexpected answer.")

        rows = []

        for progress in data["data"]:
            if not isinstance(progress, dict):
                continue

            user = progress.get("user") if isinstance(progress.get("user"), dict) else {}
            game = progress.get("game") if isinstance(progress.get("game"), dict) else {}
            try:
                minutes = max(0, int(progress.get("minutes_played") or 0))
            except (TypeError, ValueError):
                minutes = 0

            rows.append(
                {
                    "user": str(user.get("username") or ""),
                    "game_id": game.get("id"),
                    "state": str(progress.get("state") or ""),
                    "minutes": minutes,
                }
            )

        return rows

    async def count(self) -> int:
        """How many games the library holds."""
        _, total = await self._games({"limit": "1"})
        return total

    async def recent(self, limit: int = 10) -> list[dict]:
        """The games added last, newest first."""
        games, _ = await self._games(
            {"limit": str(limit), "sortBy": "created_at:DESC"}
        )
        return games

    async def search(self, text: str, limit: int = 10) -> tuple[list[dict], int]:
        """
        Games that match, and how many match in all. The server also
        searches descriptions and file paths, so the games whose title
        contains the text come first.
        """
        games, total = await self._games(
            {"search": text, "limit": "50", "sortBy": "sort_title:ASC"}
        )
        wanted = text.lower()
        games.sort(key=lambda game: wanted not in game["title"].lower())

        return games[:limit], total

    async def reindex(self) -> tuple[int, int]:
        """
        Ask the server to index its games folder again and wait for it.
        Returns the number of games before and after. The server answers
        when it is finished, which takes a while for a large library.
        """
        before = await self.count()

        try:
            await self._request(
                "PUT", "/games/reindex", timeout=self.REINDEX_TIMEOUT
            )
        except GameVaultError as ex:
            if "did not answer within" in str(ex):
                raise GameVaultError(
                    f"{ex} The re-index may still be running on the server."
                ) from ex

            raise

        return before, await self.count()
