"""Choosing the tracks of the daily mixes. No network: the monitor feeds it."""

import random
import re

from modules.torrents.music_release import normalise

# The playlists the bot keeps. It only ever changes the tracks of these;
# the names are what you see in Jellyfin and in apps such as Symfonium.
NAMES = {
    "favourites": "Daily Mix - Your Artists",
    "similar": "Daily Mix - Similar",
    "rediscover": "Daily Mix - Rediscover",
}

# ListenBrainz's own daily playlist, copied with the tracks you own.
JAMS = ("jams", "Daily Jams")

# A mix with fewer tracks than this is not written; yesterday's stays.
MINIMUM = 5

# Most tracks of one artist in one mix, when there are artists enough.
PER_ARTIST = 3

# With few artists a mix takes more of each to reach its size, but never more than this.
MOST_PER_ARTIST = 10


def per_artist_for(artists: int, size: int) -> int:
    """Tracks to take of each artist: PER_ARTIST, or more when few artists would leave the mix short of `size`."""
    return min(MOST_PER_ARTIST, max(PER_ARTIST, -(-size // max(1, artists))))


class Library:
    """The artists of a music library, found by MusicBrainz id or by name."""

    def __init__(self, artists: list[dict]):
        self.by_mbid: dict[str, dict] = {}
        self.by_name: dict[str, dict] = {}

        for artist in artists:
            name = normalise(artist.get("Name") or "")
            ids = artist.get("ProviderIds") if isinstance(artist.get("ProviderIds"), dict) else {}
            mbid = str(ids.get("MusicBrainzArtist") or ids.get("MusicBrainzAlbumArtist") or "").lower()

            if mbid:
                self.by_mbid.setdefault(mbid, artist)

            if name:
                self.by_name.setdefault(name, artist)

    def find(self, name: str, mbid: str = "") -> dict | None:
        """The library's artist for a ListenBrainz one; the id is trusted over the name."""
        return self.by_mbid.get(str(mbid or "").lower()) or self.by_name.get(normalise(name))


def owned(wanted: list[dict], library: Library) -> list[dict]:
    """
    The library's artists for `wanted` ({"name", "mbid"}), in the same
    order, each once. Artists the library does not have are left out.
    """
    found, seen = [], set()

    for entry in wanted:
        artist = library.find(entry.get("name") or "", entry.get("mbid") or "")

        if artist is not None and artist.get("Id") not in seen:
            seen.add(artist["Id"])
            found.append(artist)

    return found


def missing(wanted: list[dict], library: Library) -> list[dict]:
    """The artists in `wanted` the library does not have, in order, each once."""
    found, seen = [], set()

    for entry in wanted:
        key = normalise(entry.get("name") or "")

        if key and key not in seen and library.find(entry.get("name") or "", entry.get("mbid") or "") is None:
            seen.add(key)
            found.append(entry)

    return found


def fresh_first(tracks: list[dict], before: set[str]) -> list[dict]:
    """The tracks in the same order, but those that were in the mix last time (`before`, ids) at the end."""
    return sorted(tracks, key=lambda track: track.get("Id") in before)


def interleave(pools: list[list[dict]], size: int, per_artist: int = PER_ARTIST, rng: random.Random | None = None) -> list[dict]:
    """
    One track from each artist in turn (no artist more than `per_artist`
    times), a track only once, up to `size`, with the order shuffled a
    little so the first artist is not always first.
    """
    rng = rng or random.Random()
    queues = [list(pool)[:per_artist] for pool in pools]
    chosen, seen = [], set()

    while len(chosen) < size and any(queues):
        for queue in queues:
            while queue:
                track = queue.pop(0)

                if track.get("Id") and track["Id"] not in seen:
                    seen.add(track["Id"])
                    chosen.append(track)
                    break

            if len(chosen) >= size:
                break

    # Keep the rounds together but not their order: the first round is the
    # one with the most artists, so it is shuffled as a block.
    block = max(1, len(pools))
    rounds = [chosen[i:i + block] for i in range(0, len(chosen), block)]

    for part in rounds:
        rng.shuffle(part)

    return [track for part in rounds for track in part]


def seeds(recent: list[dict], limit: int = 15) -> list[dict]:
    """Your most played artists of the latest listens."""
    return [a for a in recent if a.get("name")][:limit]


def played_since(tracks: list[dict], since: str) -> list[dict]:
    """The tracks last played at or after `since` ("2026-12-01T00:00:00", UTC, as Jellyfin writes it)."""
    return [t for t in tracks if str((t.get("UserData") or {}).get("LastPlayedDate") or "")[:19] >= since]


def played_artists(tracks: list[dict], library: Library, lifetime: bool = False) -> list[dict]:
    """
    The artists of tracks played in Jellyfin as [{"name", "plays", "mbid"}],
    most played first. A track counts for its first artist: once, or with
    `lifetime` as often as it was ever played (Jellyfin does not say when).
    """
    found: dict[str, dict] = {}

    for track in tracks:
        names = track.get("Artists") if isinstance(track.get("Artists"), list) else []
        artist = library.find(str(names[0])) if names else None

        if artist is None or not artist.get("Id"):
            continue

        ids = artist.get("ProviderIds") if isinstance(artist.get("ProviderIds"), dict) else {}
        entry = found.setdefault(
            artist["Id"], {"name": str(artist.get("Name") or ""), "plays": 0, "mbid": str(ids.get("MusicBrainzArtist") or "")}
        )
        entry["plays"] += int((track.get("UserData") or {}).get("PlayCount") or 0) if lifetime else 1

    return sorted((a for a in found.values() if a["plays"] > 0), key=lambda a: -a["plays"])


def added_artists(first: list[dict], more: list[dict], library: Library, limit: int) -> list[dict]:
    """
    The artists of `more` that get a place in a mix of `limit` library
    artists after those of `first`. The two are never added up: a play can
    be in both.
    """
    have = {artist["Id"] for artist in owned(first, library)}
    new = [entry for entry in more if (library.find(entry["name"], entry["mbid"]) or {}).get("Id") not in have]

    return new[: max(0, limit - len(have))]


def similar_wanted(similar: dict[str, list[dict]], weights: dict[str, float], skip: set[str]) -> list[dict]:
    """
    The artists similar to the seeds, best first: how alike (0 to 1) times
    how much the seed is played. Seeds themselves (`skip`, normalised
    names) are left out.
    """
    scored: dict[str, dict] = {}

    for seed, rows in similar.items():
        for row in rows:
            key = normalise(row["name"])

            if key in skip:
                continue

            value = float(row.get("match") or 0) * float(weights.get(seed, 1.0))
            entry = scored.setdefault(key, {"name": row["name"], "mbid": row.get("mbid") or "", "score": 0.0, "because": []})
            entry["score"] += value

            if seed not in entry["because"]:
                entry["because"].append(seed)

    return sorted(scored.values(), key=lambda e: -e["score"])


def title_key(title: str) -> str:
    """A track title to compare: "(feat. X)", "[Remastered]" and the like left out."""
    return normalise(re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", str(title or ""))) or normalise(title)


def credited(track: dict, library: Library) -> list[dict]:
    """
    The library's artists on a ListenBrainz track: by MusicBrainz id first,
    else every library artist whose whole name is in the artist credit
    ("A feat. B" gives A and B).
    """
    found = [library.by_mbid[m] for m in track.get("artist_mbids") or [] if m in library.by_mbid]

    if found:
        return found

    credit = f" {normalise(track.get('artist') or '')} "
    return [artist for name, artist in library.by_name.items() if f" {name} " in credit]


def match_jams(tracks: list[dict], library: Library, artist_tracks: dict[str, list[dict]]) -> tuple[list[str], int]:
    """
    The library track ids for Daily Jams, in its order, each once, and how
    many of its tracks were not found. `artist_tracks` holds the library
    tracks of each artist id the tracks credit. Only artist and title are
    compared: the files may carry no MusicBrainz ids.
    """
    ids, seen, lacking = [], set(), 0

    for track in tracks:
        want = title_key(track.get("title") or "")
        found = ""

        for artist in credited(track, library):
            for item in artist_tracks.get(str(artist.get("Id")), []):
                if title_key(item.get("Name") or "") == want and item.get("Id"):
                    found = str(item["Id"])
                    break

            if found:
                break

        if not found:
            lacking += 1
        elif found not in seen:
            seen.add(found)
            ids.append(found)

    return ids, lacking
