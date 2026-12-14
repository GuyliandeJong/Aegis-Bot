"""
Picking new music from a listening profile. Nothing here talks to a server.

The profile is the artists played most lately. Each of the top few is a
seed; its similar artists are candidates, scored by how similar they are
and how much the seed is played. Artists already in your listening history
are left out, so every pick is new to you. For a candidate the best known
studio album is searched for, and a release is only taken when its name
holds the artist and the album, it is one album, and it is not too big.
"""

import re
import time
import unicodedata

WEEK = 7 * 24 * 60 * 60

# Words that mark an album that is not a studio album.
SKIPPED_ALBUM = re.compile(
    r"(?i)\b(live|greatest hits|best of|the very best|remix(?:es)?|karaoke|tribute|compilation|"
    r"collection|singles|bootleg|demos?|b-sides|rarities)\b"
)

# A whole discography, not one album.
DISCOGRAPHY = re.compile(
    r"(?i)discograph|complete (?:studio )?(?:albums|collection|works|recordings)|anthology|"
    r"\b(?:19|20)\d{2}\s*[-–]\s*(?:19|20)\d{2}\b"
)

SMALL_WORDS = {"the", "a", "an", "of", "and"}


# Letters that have no accent to strip: "Ágætis" is written "Agaetis" in a release name.
LETTERS = str.maketrans({"æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O", "ß": "ss", "ð": "d", "Ð": "D", "þ": "th", "Þ": "TH", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D"})


def normalise(text: str) -> str:
    """Lower case, accents and punctuation gone: "Sigur Rós" and "sigur ros" are alike."""
    folded = unicodedata.normalize("NFKD", str(text or "").translate(LETTERS)).encode("ascii", "ignore").decode()

    return " ".join(re.sub(r"[^a-z0-9]+", " ", folded.lower().replace("&", " and ")).split())


def tokens(text: str) -> list[str]:
    words = normalise(text).split()
    meaningful = [w for w in words if w not in SMALL_WORDS]

    return meaningful or words


def seeds(top: list[dict], count: int) -> list[dict]:
    """
    The artists played most that have an mbid (similar artists are looked up
    by it), each with a weight from 0 to 1 by how much it is played.
    """
    top = [a for a in top if a.get("name") and a.get("mbid")][:count]
    most = max((int(a.get("plays") or 0) for a in top), default=0) or 1

    return [
        {"name": a["name"], "mbid": a["mbid"], "weight": max(0.1, int(a.get("plays") or 0) / most)}
        for a in top
    ]


def candidates(similar: dict[str, list[dict]], weights: dict[str, float], known: set[str]) -> list[dict]:
    """
    New artists, best first: [{"name", "mbid", "score", "because": [seeds]}]. `similar`
    maps a seed to its similar artists, `weights` a seed to its weight, and
    `known` holds the normalised names of artists to leave out.
    """
    found: dict[str, dict] = {}

    for seed, artists in similar.items():
        for artist in artists:
            key = normalise(artist["name"])

            if not key or key in known or key == normalise(seed):
                continue

            entry = found.setdefault(
                key, {"name": artist["name"], "mbid": artist.get("mbid") or "", "score": 0.0, "because": []}
            )
            entry["score"] += float(artist.get("match") or 0) * weights.get(seed, 0.1)

            if seed not in entry["because"]:
                entry["because"].append(seed)

    return sorted(found.values(), key=lambda e: (-e["score"], e["name"]))


def album_choices(albums: list[str], taken: set[str]) -> list[str]:
    """The albums worth looking for, in the order given: no live or compilation albums, none picked before."""
    return [a for a in albums if a and not SKIPPED_ALBUM.search(a) and normalise(a) not in taken]


def release_ok(artist: str, album: str, result: dict, max_bytes: int) -> bool:
    """
    Whether a search result is this album and may be downloaded: its title holds
    every word of the artist and of the album, it is not a discography, it has
    someone seeding it and it is not over `max_bytes` (a size it does not state is
    not accepted).
    """
    title = str(result.get("title") or "")
    words = set(normalise(title).split())

    if not set(tokens(artist)) <= words or not set(tokens(album)) <= words:
        return False

    if DISCOGRAPHY.search(title):
        return False

    try:
        size = int(result.get("size") or 0)
        seeders = int(result.get("seeders") or 0)
    except (TypeError, ValueError):
        return False

    return 0 < size <= max_bytes and seeders > 0


def best_release(artist: str, album: str, results: list[dict], max_bytes: int) -> dict | None:
    """The first result that is the album: the search has ranked them, lossless first."""
    return next((r for r in results if release_ok(artist, album, r, max_bytes)), None)


def picked_since(picked: list[dict], now: float, days: int = 7) -> list[dict]:
    return [p for p in picked if now - float(p.get("time") or 0) < days * 24 * 60 * 60]


def room(picked: list[dict], now: float, albums: int, size: int) -> tuple[int, int]:
    """(albums, bytes) that may still be added this week."""
    week = picked_since(picked, now)

    return max(0, albums - len(week)), max(0, size - sum(int(p.get("size") or 0) for p in week))
