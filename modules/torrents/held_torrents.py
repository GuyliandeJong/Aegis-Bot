"""
Torrents another module still needs in qBittorrent.

The seeding cleanup leaves them out: it removes a torrent and keeps its
files, after which nothing can delete those files through qBittorrent any
more. The music rotation holds the albums that it will delete later.
"""

from utils.logger import logger


# Functions that return the info hashes (lower case) they hold.
HOLDERS = []


def add_holder(holder) -> None:
    if holder not in HOLDERS:
        HOLDERS.append(holder)


def held() -> set[str]:
    hashes: set[str] = set()

    for holder in HOLDERS:
        try:
            hashes |= holder()
        except Exception:
            logger.exception("[Torrents] A list of held torrents could not be read.")

    return hashes


def without_held(torrents: list[dict]) -> list[dict]:
    hashes = held()

    return [t for t in torrents if str(t.get("hash") or "").lower() not in hashes]
