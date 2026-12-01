"""Titles people want, that were not found yet."""

import json
import re
import time
import uuid

from config.paths import DATA_DIR
from modules.torrents import pc_library
from modules.torrents.release_name import music_title, parse, pc_title
from utils.logger import logger


STATE_FILE = DATA_DIR / "watchlist.json"

# Per person, so one person cannot fill the list for everyone.
MAX_PER_USER = 25

_entries: list[dict] | None = None


def _load() -> list[dict]:
    global _entries

    if _entries is not None:
        return _entries

    _entries = []

    if STATE_FILE.exists():
        try:
            with STATE_FILE.open("r") as file:
                data = json.load(file)

            if isinstance(data, list):
                _entries = [
                    entry
                    for entry in data
                    if isinstance(entry, dict)
                    and entry.get("id")
                    and entry.get("query")
                ]

        except Exception as ex:
            logger.error(
                "[Watchlist] Failed to load %s: %s",
                STATE_FILE,
                ex,
            )

    return _entries


def _save() -> None:
    temporary = STATE_FILE.with_suffix(".tmp")

    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

        with temporary.open("w") as file:
            json.dump(_load(), file, indent=4)

        temporary.replace(STATE_FILE)

    except Exception as ex:
        logger.error(
            "[Watchlist] Failed to save %s: %s",
            STATE_FILE,
            ex,
        )


def mark_seen(entry_id: str, keys: list[str]) -> None:
    """
    Remember releases that were found for an entry, so only a release
    not in the list counts as new the next time. The entry itself stays
    until the title is downloaded (see downloaded()).
    """
    for entry in _load():
        if entry["id"] == entry_id:
            seen = [key for key in entry.get("seen", []) if key not in keys]
            entry["seen"] = (seen + [str(key) for key in keys])[-200:]
            _save()
            return


_STOP_WORDS = {"a", "an", "and", "of", "the"}
_YEAR = re.compile(r"(?:19|20)\d{2}")
_SEASON = re.compile(r"s\d{1,2}")


def _words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower().replace("'", ""))

    return [word for word in words if word not in _STOP_WORDS]


def matches(query: str, name: str, category: str) -> bool:
    """
    Whether a downloaded torrent is the title on a watchlist.

    Strict on purpose: the whole title must be the same, so downloading
    "Heat Wave" does not remove "Heat", and "Hades II" does not remove
    "Hades". A title that is left on the list by mistake costs one
    removal; one removed by mistake is silently lost.
    """
    if category == "PC":
        return pc_library.normalise(pc_title(name)) == pc_library.normalise(query)

    if category == "Music":
        wanted = [w for w in _words(query) if not _YEAR.fullmatch(w)]
        found = [w for w in _words(music_title(name)) if not _YEAR.fullmatch(w)]

        return bool(wanted) and wanted == found

    parsed = parse(name)
    wanted = _words(query)
    season = None

    if wanted and _SEASON.fullmatch(wanted[-1]):
        season = int(wanted[-1][1:])
        wanted = wanted[:-1]

    title = _words(parsed["title"])
    year = None

    if title == wanted:
        pass
    elif wanted and _YEAR.fullmatch(wanted[-1]) and title == wanted[:-1]:
        year = int(wanted[-1])
    else:
        return False

    if not title:
        return False

    if year and parsed["year"] and parsed["year"] != year:
        return False

    if season and parsed["season"] and parsed["season"] != season:
        return False

    return True


def downloaded(name: str, category: str) -> list[dict]:
    """
    Remove the watchlist entries a finished download satisfies, for
    anyone: once the title is on the server it is no longer waited for.
    Returns the removed entries.
    """
    removed = [
        entry
        for entry in list(_load())
        if entry["category"] == category and matches(entry["query"], name, category)
    ]

    for entry in removed:
        remove(entry["id"])

    return removed


def result_key(result: dict) -> str:
    """
    Identifies a torrent result across searches: its info hash, or the
    indexer and title when the indexer gives no hash.
    """
    info_hash = str(result.get("info_hash") or "").strip().lower()

    if info_hash:
        return info_hash

    return f"{result.get('indexer')}|{result.get('title')}".lower()[:200]


def add(
    query: str,
    category: str,
    user_id: int,
    channel_id: int,
    seen: list[str] | None = None,
) -> tuple[bool, str]:
    """
    Add a title to someone's watchlist.

    Returns (added, reason). The same title in the same category is
    only listed once per person.

    `seen` holds the result_key of releases the person has already
    seen and did not want; the entry only counts releases not in it as
    found. Without it, any result counts.
    """
    query = " ".join(str(query or "").split())

    if not query:
        return False, "There is nothing to watch for."

    mine = for_user(user_id)

    for entry in mine:
        if (
            entry["query"].lower() == query.lower()
            and entry["category"] == category
        ):
            return False, f"**{query}** is already on your watchlist."

    if len(mine) >= MAX_PER_USER:
        return False, (
            f"Your watchlist is full ({MAX_PER_USER} titles). Remove "
            "one with `/torrent watchlist` first."
        )

    entry = {
        "id": uuid.uuid4().hex[:12],
        "query": query,
        "category": category,
        "user_id": str(user_id),
        "channel_id": str(channel_id or ""),
        "added": int(time.time()),
    }

    if seen:
        entry["seen"] = [str(key) for key in seen][:100]

    _load().append(entry)
    _save()

    return True, ""


def remove(entry_id: str) -> dict | None:
    """Remove one entry; returns it, or None when it was not there."""
    entries = _load()

    for index, entry in enumerate(entries):
        if entry["id"] == entry_id:
            del entries[index]
            _save()
            return entry

    return None


def for_user(user_id) -> list[dict]:
    return [
        entry
        for entry in _load()
        if entry.get("user_id") == str(user_id)
    ]


def all_entries() -> list[dict]:
    return list(_load())
