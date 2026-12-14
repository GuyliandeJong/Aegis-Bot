"""
Match typed or torrent text against the albums of a Jellyfin music library.

Jellyfin's own search only finds a name inside the name, so "Solar Fields
Movements" would never find the album "Movements". The albums are listed
once and compared here.
"""

import re

from modules.torrents.music_release import normalise, tokens


# An album counts as the one named only when the text is mostly the
# artist and the album. A self-titled "Weezer" must not claim "Weezer
# Pinkerton": that text is half another album's name.
COVERAGE = 0.7

# Words a release name adds around the artist and the album.
NOISE = {
    "flac", "mp3", "aac", "ogg", "opus", "wav", "alac", "lossless", "cd", "web",
    "vinyl", "lp", "rip", "kbps", "bit", "khz", "hires", "remastered", "remaster",
    "mqa", "v0", "v2", "cbr", "vbr", "discography",
}

YEAR = re.compile(r"(?:19|20)\d{2}")


def artists_of(album: dict) -> list[str]:
    """Every artist name Jellyfin gives for an album."""
    names = [str(album.get("AlbumArtist") or "").strip()]

    for entry in album.get("AlbumArtists") or []:
        if isinstance(entry, dict):
            names.append(str(entry.get("Name") or "").strip())

    return [name for name in dict.fromkeys(names) if name]


def matches(text: str, album: dict) -> bool:
    """Whether `text` names this album by one of its artists."""
    name = set(tokens(str(album.get("Name") or "")))
    wanted = set(tokens(text))

    if not name or not name <= wanted:
        return False

    for artist in artists_of(album):
        own = name | set(tokens(artist))

        if not set(tokens(artist)) <= wanted:
            continue

        # Years, bit rates and format words around the names do not count
        # against the match; any other extra word does.
        kept = {
            word
            for word in wanted
            if word in own
            or not (word.isdigit() or YEAR.fullmatch(word) or word in NOISE)
        }

        if len(own) / len(kept) >= COVERAGE:
            return True

    return False


def label(album: dict) -> str:
    """"Artist — Album" for showing in Discord."""
    artists = artists_of(album)
    name = str(album.get("Name") or "").strip()

    return f"{artists[0]} — {name}" if artists else name
