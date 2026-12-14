"""
Telling whether a search result is the music release that was asked for.
Nothing here talks to a server.

A release is accepted when its title holds every meaningful word of what was
asked for, it is not a whole discography, someone is seeding it and it states
a size that is not over the limit. Both the music discovery and the
"Download best match" button of a Music search use these rules.
"""

import re
import unicodedata

GIB = 1024 ** 3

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

    # An apostrophe joins: "Mirror's" and "Mirrors" are the same word.
    return " ".join(re.sub(r"[^a-z0-9]+", " ", folded.lower().replace("'", "").replace("&", " and ")).split())


def tokens(text: str) -> list[str]:
    words = normalise(text).split()
    meaningful = [w for w in words if w not in SMALL_WORDS]

    return meaningful or words


def release_ok(wanted: str, result: dict, max_bytes: int) -> bool:
    """
    Whether `result` is what `wanted` names and may be downloaded: its title
    holds every meaningful word of `wanted`, it is not a discography, it has
    someone seeding it and it states a size over zero and not over `max_bytes`
    (a size it does not state is not accepted).
    """
    title = str(result.get("title") or "")
    words = set(normalise(title).split())

    if not set(tokens(wanted)) <= words or not tokens(wanted):
        return False

    if DISCOGRAPHY.search(title):
        return False

    try:
        size = int(result.get("size") or 0)
        seeders = int(result.get("seeders") or 0)
    except (TypeError, ValueError):
        return False

    return 0 < size <= max_bytes and seeders > 0


def best_index(wanted: str, results: list[dict], max_bytes: int) -> int | None:
    """
    The position of the first result that is `wanted` (the search has ranked
    them, lossless first), or None when none is.
    """
    for position, result in enumerate(results):
        if release_ok(wanted, result, max_bytes):
            return position

    return None
