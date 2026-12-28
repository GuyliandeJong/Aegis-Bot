"""
Which of the albums the music jobs downloaded leave again, and which stay.

Two small files: the albums kept by hand (`/music keep`), written only by the
command, and what the rotation did, written only by the monitor. So a press
on one while the other runs is never lost.
"""

import json
from pathlib import Path, PurePosixPath

from config.paths import DATA_DIR
from utils import env


KEEP_FILE = DATA_DIR / "music_keep.json"
STATE_FILE = DATA_DIR / "music_rotation_state.json"
PICKS_FILE = DATA_DIR / "music_discovery_state.json"

DAY = 24 * 60 * 60

# Longer than the week the download limits look back.
LEAST_DAYS = 14
MOST_DAYS = 365

# An album is announced this many days before it is deleted.
NOTICE_DAYS = 3


def days() -> int:
    """MUSIC_ROTATE_DAYS: 0 is off."""
    value = env.number("MUSIC_ROTATE_DAYS", 0)

    return 0 if value <= 0 else min(MOST_DAYS, max(LEAST_DAYS, value))


def read(path: Path) -> dict:
    """The JSON object in a file; empty when there is no file. Raises when it cannot be read."""
    if not path.exists():
        return {}

    data = json.loads(path.read_text())

    if not isinstance(data, dict):
        raise ValueError(f"{path.name} does not hold an object")

    return data


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=4))
    temporary.replace(path)


def state() -> dict:
    return {"day": "", "next": 0, "notice": {}, "removed": {}, "stays": {}, **read(STATE_FILE)}


def picks() -> list[dict]:
    """The downloaded albums, oldest first, that have a hash to find them by."""
    return [p for p in read(PICKS_FILE).get("picked") or [] if isinstance(p, dict) and p.get("hash")]


def kept() -> dict[str, dict]:
    """The albums kept by hand: hash -> {"artist", "album", "time"}."""
    return read(KEEP_FILE)


def keep(pick: dict, now: float) -> None:
    write(KEEP_FILE, {**kept(), pick["hash"]: {"artist": pick["artist"], "album": pick["album"], "time": int(now)}})


def unkeep(info_hash: str) -> None:
    write(KEEP_FILE, {key: value for key, value in kept().items() if key != info_hash})


def present() -> list[dict]:
    """The picks that the rotation has not deleted."""
    removed = state()["removed"]

    return [p for p in picks() if p["hash"] not in removed]


def held() -> set[str]:
    """The torrents the rotation needs to be able to delete their album later."""
    if not days():
        return set()

    stays, by_hand = state()["stays"], kept()

    return {p["hash"] for p in present() if p["hash"] not in stays and p["hash"] not in by_hand}


def leaves(pick: dict, notice: dict) -> float:
    """When an album is deleted: its days are over and it was announced long enough ago."""
    end = float(pick.get("time") or 0) + days() * DAY
    announced = float(notice.get(pick["hash"]) or 0)

    return max(end, announced + NOTICE_DAYS * DAY) if announced else end


def folder_of(torrent: dict) -> str:
    """The name of the torrent's own folder; "" when it has none, so that nothing is matched by mistake."""
    content = str(torrent.get("content_path") or "").rstrip("/")
    save = str(torrent.get("save_path") or "").rstrip("/")

    return "" if not content or content == save else PurePosixPath(content).name


def inside(folder: str, items: list[dict]) -> list[dict]:
    """The Jellyfin items whose path goes through a folder of this name."""
    return [i for i in items if folder and folder in PurePosixPath(str(i.get("Path") or "")).parts]


def liked_albums(items: list[dict]) -> list[dict]:
    """
    Liked albums and tracks as one row per album, by artist: {"artist",
    "album", "whole" (the album itself is liked), "songs"}.
    """
    rows: dict[tuple[str, str], dict] = {}

    for item in items:
        whole = item.get("Type") == "MusicAlbum"
        artist = str(item.get("AlbumArtist") or next(iter(item.get("Artists") or []), "") or "Unknown artist")
        album = str((item.get("Name") if whole else item.get("Album")) or "Unknown album")
        row = rows.setdefault((artist.casefold(), album.casefold()), {"artist": artist, "album": album, "whole": False, "songs": []})

        if whole:
            row["whole"] = True
        else:
            row["songs"].append(str(item.get("Name") or "?"))

    return [rows[key] for key in sorted(rows)]
