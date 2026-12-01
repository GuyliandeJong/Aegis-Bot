"""
Versions in file and release names, and whether a release is newer.

A name can carry a version ("v1.2.3", "1.5.2194.8") and a build number
("Build 20598772", GOG's "(81108)"). Only like is compared with like: a
version with a version, a build with a build. "(v1.0.0)" and "(v1.0)"
are what packed games are usually named when nobody knows the version,
so they count as a placeholder, not as a version.

Nothing here talks to a server; it works on names and dates.
"""

import email.utils
import re
from dataclasses import dataclass
from datetime import datetime, timezone


VERSION = re.compile(r"(?i)(?:^|[^0-9a-z])v?(\d+\.\d+(?:\.\d+){0,2})(?![0-9])")
BUILD = re.compile(r"(?i)build[ ._]?(\d{3,9})|\((\d{5,6})\)")
PLACEHOLDERS = {(1, 0), (1, 0, 0)}


@dataclass(frozen=True)
class Have:
    """What is known about the version you have."""

    # "version", "build", "placeholder" or "none".
    kind: str
    # A tuple of numbers for a version, (build,) for a build, else None.
    value: tuple | None

    def describe(self) -> str:
        if self.kind == "version":
            return "v" + ".".join(str(n) for n in self.value)

        if self.kind == "build":
            return f"build {self.value[0]}"

        return "no version known"


@dataclass(frozen=True)
class Candidate:
    """A release that may be newer than what you have."""

    result: dict
    # "update": its version or build is higher than yours.
    # "newer": it was published after your baseline and names a version.
    confidence: str
    version: tuple | None
    build: int | None
    date: datetime | None

    def label(self) -> str:
        if self.version:
            return "v" + ".".join(str(n) for n in self.version)

        if self.build:
            return f"build {self.build}"

        return "newer release"


def versions_in(text: str) -> tuple[list[tuple], list[int]]:
    """The version-like numbers and the build numbers in a name."""
    text = str(text or "")
    versions = [
        tuple(int(part) for part in match.group(1).split("."))
        for match in VERSION.finditer(text)
    ]
    builds = [
        int(match.group(1) or match.group(2)) for match in BUILD.finditer(text)
    ]

    return versions, builds


def parse_date(text) -> datetime | None:
    """A date from a Jackett item (RFC 822), as an aware datetime."""
    try:
        parsed = email.utils.parsedate_to_datetime(str(text))
    except (TypeError, ValueError):
        return None

    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def scheme(version: tuple) -> str:
    """
    "date" for 2026.08.20 style versions (a year, then a month), else
    "version". The two are never compared with each other.
    """
    if len(version) >= 2 and 1990 <= version[0] <= 2100 and 1 <= version[1] <= 12:
        return "date"

    return "version"


def comparable(have: tuple, other: tuple) -> bool:
    """
    Whether two versions can be put in order: the same kind (not a date
    against a version) and the same number of parts. 1.0.20385 and 1.03
    are not the same sort of number, so 1.03 is not "higher".
    """
    return len(have) == len(other) and scheme(have) == scheme(other)


def have_version(names: list[str]) -> Have:
    """
    The best version, else build, the given names carry. Names are file
    names, plus the name of the torrent the game came from when known.
    """
    versions, builds = [], []

    for name in names:
        found_versions, found_builds = versions_in(name)
        versions += found_versions
        builds += found_builds

    real = [version for version in versions if version not in PLACEHOLDERS]

    if real:
        return Have("version", max(real))

    if builds:
        return Have("build", (max(builds),))

    if versions:
        return Have("placeholder", None)

    return Have("none", None)


def comparable_to(have: Have, version: tuple) -> bool:
    return have.kind == "version" and comparable(have.value, version)


def not_higher(have: Have, version: tuple) -> bool:
    """
    A version with another number of parts that is certainly not higher:
    padded with zeros it is not above yours (1.4 against 1.5.2194.8). One
    that would be above is unclear (1.03 against 1.0.20385) and says
    nothing.
    """
    if have.kind != "version" or scheme(version) != scheme(have.value) or len(version) == len(have.value):
        return False

    size = max(len(version), len(have.value))
    pad = lambda v: tuple(v) + (0,) * (size - len(v))

    return pad(version) <= pad(have.value)


def assess(have: Have, baseline: datetime | None, results: list[dict]) -> list[Candidate]:
    """
    The releases that look newer than what you have, best first.

    - "update": the release names a version of the same kind and length
      as yours (see comparable()) or a build, and it is higher.
    - "newer": nothing comparable, but it was published after the
      baseline and names a version or build. A release with the same or
      a lower comparable version is never newer, whatever its date: it
      is a re-upload. A version of another kind (a date against a
      version, 1.03 against 1.0.20385) is not comparable, so it can only
      be "newer", never an "update".

    Best first: updates before newer, then the highest version, then the
    most seeders, then the latest date.
    """
    found = []

    for result in results:
        versions, builds = versions_in(result.get("title", ""))
        top_version = max(versions) if versions else None
        top_build = max(builds) if builds else None
        date = parse_date(result.get("publish_date"))
        ordered = False
        higher = False

        # The highest version of the same kind and length as yours.
        same = [v for v in versions if comparable_to(have, v)]

        if have.kind == "version" and same:
            top_version = max(same)
            ordered = True
            higher = top_version > have.value
        elif have.kind == "version" and versions and all(not_higher(have, v) for v in versions):
            ordered = True
        elif have.kind == "build" and top_build is not None:
            ordered = True
            higher = top_build > have.value[0]

        # With only a placeholder to go by, a release called v1.0.0 is
        # most likely the one you have.
        same_placeholder = (
            have.kind == "placeholder"
            and top_version is not None
            and top_version in PLACEHOLDERS
            and not builds
        )

        if higher:
            confidence = "update"
        elif ordered or same_placeholder:
            continue
        elif baseline and date and date > baseline and (versions or builds):
            confidence = "newer"
        else:
            continue

        found.append(Candidate(result, confidence, top_version, top_build, date))

    epoch = datetime.fromtimestamp(0, timezone.utc)

    found.sort(
        key=lambda c: (
            c.confidence == "update",
            c.version or (),
            c.build or 0,
            int(c.result.get("seeders") or 0),
            c.date or epoch,
        ),
        reverse=True,
    )

    return found
