"""
Match typed or torrent text against the albums of a Jellyfin music library.

Jellyfin's own search only finds a name inside the name, so "Solar Fields
Movements" would never find the album "Movements". The albums are listed
once and compared here.
"""

import re
from pathlib import Path

from modules.torrents.music_release import normalise, tokens


# An album counts as the one named only when the text is mostly the
# artist and the album. A self-titled "Weezer" must not claim "Weezer
# Pinkerton": that text is half another album's name.
COVERAGE = 0.8

# Words a release name adds around the artist and the album.
NOISE = {
    "flac", "mp3", "aac", "ogg", "opus", "wav", "alac", "lossless", "cd", "web",
    "vinyl", "lp", "rip", "kbps", "bit", "khz", "hires", "hi", "res", "dl",
    "remastered", "remaster", "mqa", "v0", "v2", "cbr", "vbr", "discography",
}

# Words that make a release another edition of an album. "Album (Deluxe)" is
# not the album you own when only "Album" is in the library.
EDITIONS = {
    "deluxe", "expanded", "anniversary", "special", "collectors", "collector", "limited",
    "extended", "super", "ultimate", "platinum", "legacy", "redux", "reissue",
}

YEAR = re.compile(r"(?:19|20)\d{2}")

# "24bit", "96khz", "320kbps".
UNIT = re.compile(r"\d+(?:bit|khz|hz|kbps)")

# Release names put the format in square brackets and end with "-GROUP".
BRACKETS = re.compile(r"\[[^\]]*\]")
GROUP = re.compile(r"(?<=\S)-[A-Za-z0-9]+\s*$")


def artists_of(album: dict) -> list[str]:
    """Every artist name Jellyfin gives for an album."""
    names = [str(album.get("AlbumArtist") or "").strip()]

    for entry in album.get("AlbumArtists") or []:
        if isinstance(entry, dict):
            names.append(str(entry.get("Name") or "").strip())

    return [name for name in dict.fromkeys(names) if name]


def score(text: str, album: dict) -> float:
    """
    How well `text` names this album: 0 when it does not, up to 1 when
    the text is only the artist and the album, and 2 when it is the name
    of the album's own folder (what qBittorrent creates for a download).
    """
    folder = normalise(Path(str(album.get("Path") or "")).name)

    if folder and folder == normalise(text):
        return 2.0

    name = set(tokens(str(album.get("Name") or "")))
    wanted = set(tokens(text))

    if not name or not name <= wanted:
        return 0.0

    shown = set(tokens(GROUP.sub("", BRACKETS.sub(" ", text))))

    # The text names an edition the album is not.
    if (shown & EDITIONS) - name:
        return 0.0

    best = 0.0

    for artist in artists_of(album):
        who = set(tokens(artist))

        if not who <= wanted:
            continue

        own = name | who

        # Years, units such as 24bit and format words do not count
        # against the match; any other extra word, a number too, does.
        extra = {
            word
            for word in shown - own
            if not (YEAR.fullmatch(word) or UNIT.fullmatch(word) or word in NOISE)
        }

        best = max(best, len(own) / (len(own) + len(extra)))

    return best if best >= COVERAGE else 0.0


def matches(text: str, album: dict) -> bool:
    """Whether `text` names this album by one of its artists."""
    return score(text, album) > 0


def best(text: str, albums: list[dict]) -> dict | None:
    """The album `text` names best, the first when two are equal."""
    top, found = 0.0, None

    for album in albums:
        value = score(text, album)

        if value > top:
            top, found = value, album

    return found


def label(album: dict) -> str:
    """"Artist — Album" for showing in Discord."""
    artists = artists_of(album)
    name = str(album.get("Name") or "").strip()

    return f"{artists[0]} — {name}" if artists else name
