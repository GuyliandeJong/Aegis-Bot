"""
Looks through the game library on disk for what does not follow the naming
convention or is there twice. It only reads: it never renames or removes.

The library folders are the ones GameVault indexes ("Windows", "Linux",
"_updates") inside PC_GAMES_DIR. A file is "<Title> (v1.2.3) (W_P) (2024).7z":
a title, a version, a type tag, and a year when the title needs one.
"""

import os
import re

from modules.gamevault import repackage, versions
from modules.torrents import pc_library

LIBRARY = ("windows", "linux", "_updates")

# What GameVault reads as a game; anything else in a folder is left alone.
ARCHIVES = (*repackage.FORMATS, ".rar", ".iso")

# Folder, then a title folder, then the file: three levels below a library folder.
DEPTH = 3

TYPE_TAG = re.compile(r"\(([WL])_[A-Z]+\)")
TAGS = re.compile(r"\([^)]*\)")
LABEL = re.compile(r"\(v([^)]+)\)")

# What a packed game is named when nobody knew the version.
PLACEHOLDER_LABELS = {"1", "1.0", "1.0.0"}


def scan(games_dir: str) -> dict:
    """
    {"files": [{"name", "path", "folder", "size"}], "partial": [paths],
    "empty": [paths]} for the library folders under games_dir. Symlinks and
    hidden entries are skipped, and nothing is opened.
    """
    found = {"files": [], "partial": [], "empty": []}

    try:
        top = [e for e in os.scandir(games_dir) if e.is_dir(follow_symlinks=False) and e.name.lower() in LIBRARY]
    except OSError:
        return found

    for root in sorted(top, key=lambda e: e.name.lower()):
        _walk(root.path, root.name, 1, found)

    return found


def _walk(path: str, folder: str, depth: int, found: dict) -> None:
    try:
        entries = sorted(os.scandir(path), key=lambda e: e.name.lower())
    except OSError:
        return

    visible = [e for e in entries if not e.name.startswith(".")]

    if not visible and depth > 1:
        found["empty"].append(path)

    for entry in visible:
        if entry.is_symlink():
            continue

        if entry.is_dir(follow_symlinks=False):
            if depth < DEPTH:
                _walk(entry.path, folder, depth + 1, found)
        elif entry.name.endswith(repackage.PARTIAL):
            found["partial"].append(entry.path)
        elif entry.name.lower().endswith(ARCHIVES):
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                size = 0

            found["files"].append({"name": entry.name, "path": entry.path, "folder": folder, "size": size})


def kind(name: str) -> str | None:
    """The type tag of a file name ("W_P"), or None when it has none."""
    match = TYPE_TAG.search(name)
    return match.group(0).strip("()") if match else None


def title_key(name: str) -> str:
    """The game a file is, for comparison: its title and type tag, nothing else."""
    stem = os.path.splitext(name)[0]
    title = TAGS.sub(" ", stem)

    return f"{pc_library.normalise(title)}|{kind(name) or ''}"


def label(name: str) -> str | None:
    """
    The text of a "(v...)" in a name that says something: "21737428" in
    "(v21737428)", but nothing for the placeholders "(v1.0)" and "(v1.0.0)".
    Not every release has dotted numbers: some are a build or a date.
    """
    match = LABEL.search(name)

    if not match or match.group(1).strip().lower() in PLACEHOLDER_LABELS:
        return None

    return match.group(1).strip()


def version_key(name: str) -> tuple | None:
    """
    The version, else the build, else a "(v...)" label a name carries; None
    when it has none of them.
    """
    found, builds = versions.versions_in(name)
    real = [v for v in found if v not in versions.PLACEHOLDERS]

    if real:
        return ("v", max(real))

    if builds:
        return ("b", max(builds))

    text = label(name)

    return ("l", text.lower()) if text else None


def audit(scanned: dict) -> dict:
    """
    What is wrong, by kind: "untagged" (no type tag), "unversioned" (no
    version in the name), "duplicates" (groups of files that are the same game
    at the same version, or the same game twice with no version to tell
    them apart), "older" (files with a lower version of a game that has a
    higher one) and the "partial" and "empty" leftovers from the scan.
    Each list holds file paths or, for the groups, lists of paths.
    """
    files = scanned["files"]
    result = {
        "untagged": [f["path"] for f in files if not kind(f["name"])],
        "unversioned": [f["path"] for f in files if version_key(f["name"]) is None],
        "duplicates": [],
        "older": [],
        "partial": list(scanned["partial"]),
        "empty": list(scanned["empty"]),
    }

    games: dict[str, list[dict]] = {}

    for file in files:
        games.setdefault(title_key(file["name"]), []).append(file)

    for group in games.values():
        if len(group) < 2:
            continue

        same: dict[tuple | None, list[dict]] = {}

        for file in group:
            same.setdefault(version_key(file["name"]), []).append(file)

        for members in same.values():
            if len(members) > 1:
                result["duplicates"].append([f["path"] for f in members])

        # Two files can share a name in different folders.
        paths: dict[str, list[str]] = {}

        for file in group:
            paths.setdefault(file["name"], []).append(file["path"])

        older = set()

        for name in paths:
            older.update(repackage.older_versions(list(paths), name))

        result["older"] += sorted(path for name in older for path in paths[name])

    result["duplicates"].sort()
    result["older"].sort()

    return result
