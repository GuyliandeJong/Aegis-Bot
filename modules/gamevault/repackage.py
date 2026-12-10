"""
Packs a finished game download into one archive GameVault can list.

GameVault reads a game's version from "(v1.2.3)" in the file name and
its release year from "(2024)", and groups files with the same title
and year as versions of one game. So the new archive is named after the
file you already have: the same title, year and other tags, with only
the version replaced. The format follows what your library already uses
(GAMEVAULT_REPACKAGE_FORMAT=auto): 7z, zip or tar.

Everything here works on files and runs in a thread (a game can be
100 GiB). The archive is written under a temporary name GameVault does
not index and renamed when it is complete and checked, so GameVault
never sees half a file. Nothing is deleted here.
"""

import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from modules.gamevault import versions
from modules.torrents import pc_library
from modules.torrents.release_name import pc_title
from utils import theme
from utils.formatting import format_bytes, format_compact_duration


# The formats the bot can make, and what 7-Zip's program may be called.
FORMATS = (".7z", ".zip", ".tar")
SEVEN_ZIP = ("7z", "7zz", "7za", "7zr")

# Free space needed beyond the size of the download itself.
SPARE = 1024 ** 3

PARTIAL = ".partial"


class RepackageError(Exception):
    """Packing stopped; the message is suitable for showing in Discord."""


def find_7z() -> str | None:
    for name in SEVEN_ZIP:
        found = shutil.which(name)

        if found:
            return found

    return None


def pick_format(existing: list[str], setting: str = "auto") -> str:
    """
    The extension to make: the setting when it names one, else the one
    most of `existing` (file names of this game, then of the library)
    use among the formats the bot can make, else .zip. A 7z without
    7-Zip installed falls back to .zip.
    """
    setting = (setting or "auto").strip().lower().lstrip(".")

    if setting != "auto":
        chosen = "." + setting

        if chosen not in FORMATS:
            raise RepackageError(f"GAMEVAULT_REPACKAGE_FORMAT must be auto, 7z, zip or tar, not {setting}.")
    else:
        counts: dict[str, int] = {}

        for name in existing:
            ext = os.path.splitext(name)[1].lower()

            if ext in FORMATS:
                counts[ext] = counts.get(ext, 0) + 1

        chosen = max(counts, key=lambda e: (counts[e], e == ".7z")) if counts else ".zip"

    if chosen == ".7z" and find_7z() is None:
        if setting != "auto":
            raise RepackageError("7z was asked for, but 7-Zip is not installed in the bot's container.")

        return ".zip"

    return chosen


def version_tag(label: str) -> str:
    """The text for "(v...)": 'v1.2.0' stays, 'build 123' becomes 'v123'."""
    label = str(label or "").strip()
    build = re.fullmatch(r"(?i)build[ ._]?(\d+)", label)

    if build:
        return f"v{build.group(1)}"

    return label if re.fullmatch(r"(?i)v\d[\w.\-+]*", label) else "v" + re.sub(r"[^\w.\-+]", "", label)


def installer_set(source: Path) -> bool:
    """
    Whether a download is an installer (a GOG setup_*.exe, usually with
    .bin parts) and not a game to run from its folder. GameVault reads a
    "(W_P)" in the name as "portable" and would not run the installer.
    """
    if source.is_file():
        return False

    for pattern in ("setup*.exe", "*/setup*.exe"):
        if any(source.glob(pattern)) or any(source.glob(pattern.replace("setup", "SETUP"))):
            return True

    return False


def new_name(existing: str | None, title: str, tag: str, ext: str, installer: bool = False) -> str:
    """
    The archive's name. With an existing file name its tags are kept and
    only the version is replaced ("Hades II (2024) (v1.0.0).7z" becomes
    "Hades II (2024) (v1.1.0).7z"); without one, "<title> (<tag>)<ext>".
    For an installer set a kept "(W_P)" (portable) becomes "(W_S)" (setup).
    """
    if existing:
        stem = os.path.splitext(os.path.basename(existing))[0]

        if re.search(r"\(v[^)]+\)", stem):
            stem = re.sub(r"\(v[^)]+\)", f"({tag})", stem, count=1)
        else:
            stem = f"{stem} ({tag})"
    else:
        stem = f"{title} ({tag})"

    if installer:
        stem = stem.replace("(W_P)", "(W_S)")

    # One name, never a path; nothing a file system or GameVault would mind.
    stem = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")

    return (stem or "Game") + ext


# One string: the settings check reads a quoted NAME_LIKE_THIS as a setting.
SETUP_TAG, PORTABLE_TAG = "W_S W_P".split()


def split_year(title: str) -> tuple[str, str | None]:
    """"Cairn (2026)" becomes ("Cairn", "2026"); a title without a year keeps None."""
    text = str(title or "")
    match = re.search(r"\s*\(((?:19|20)\d{2})\)\s*$", text)

    if not match:
        return text, None

    return text[: match.start()], match.group(1)


def _clean(text: str) -> str:
    """Nothing a file system or GameVault would mind; one space between words."""
    text = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", str(text or ""))

    return re.sub(r"\s+", " ", text).strip(" .")


# A download "resembles" a title when this share of the title's words is in its name.
RESEMBLES = 0.5


def resemblance(title: str, name: str) -> float:
    """
    How much a download's name looks like a game's title: the share of the
    title's words (year and filler words left out, "VI" and "6" the same)
    found in the name, from 0 to 1. A light check, not a match: it only
    ranks and warns.
    """
    words = [w for w in pc_library.normalise(split_year(title)[0]).split() if w not in pc_library.STOP_WORDS]

    if not words:
        return 0.0

    found = set(pc_library.normalise(name).split()) | set(pc_library.normalise(pc_title(name)).split())

    return sum(word in found for word in words) / len(words)


def folder_name(title: str) -> str:
    """A game's folder, like those in the library: its title without the year."""
    return _clean(split_year(title)[0]) or "Game"


def new_game_name(title: str, tag: str, ext: str, installer: bool) -> str:
    """
    The archive of a game GameVault does not have, named like the ones in
    the library: "<Title> (<version>) (W_S) (<year>).7z". (W_S) is the tag
    for an installer set, (W_P) for a game that runs from its folder; the
    year is left out when the title has none.
    """
    base, year = split_year(title)
    stem = f"{_clean(base) or 'Game'} ({tag}) ({SETUP_TAG if installer else PORTABLE_TAG})"

    if year:
        stem += f" ({year})"

    return stem + ext


def source_stats(source: Path) -> tuple[int, int]:
    """(files, bytes) of a folder or of one file."""
    if source.is_file():
        return 1, source.stat().st_size

    files = size = 0

    for folder, _dirs, names in os.walk(source):
        for name in names:
            path = Path(folder) / name

            if path.is_symlink():
                continue

            files += 1
            size += path.stat().st_size

    return files, size


def check_space(folder: Path, needed: int) -> None:
    free = shutil.disk_usage(folder).free

    if free < needed + SPARE:
        raise RepackageError(
            f"Not enough free space for the archive: {free // 1024 ** 3} GiB free, "
            f"about {(needed + SPARE) // 1024 ** 3} GiB needed."
        )


def _members(source: Path):
    """(path, name inside the archive) of every file, folders kept by name."""
    if source.is_file():
        yield source, source.name
        return

    for folder, _dirs, names in os.walk(source):
        for name in sorted(names):
            path = Path(folder) / name

            if not path.is_symlink():
                yield path, str(path.relative_to(source.parent))


EXTRAS = re.compile(
    r"(?i)(?:^|[^a-z0-9])(?:update[ ._-]?only|dlc[ ._-]?only|patch|hotfix|soundtrack|ost|artbook|demo|"
    r"crack[ ._-]?only|crackfix|trainer)(?:$|[^a-z0-9])|[ ._-]update[ ._-]v?\d"
)


def is_extra(name: str) -> bool:
    """
    Whether a release name is an add-on and not a game: an update-only or
    patch release, a soundtrack, an artbook, a demo, a crack or a trainer.
    Such a release is never packed as a new game by itself (packing one by
    hand with /gamevault repackage still works).
    """
    return bool(EXTRAS.search(str(name or "")))


# Folders of the PC games folder that are not downloads.
LIBRARY_FOLDERS = {"windows", "linux", "_updates", "lost+found", "@eadir", "#recycle"}


def scan_pc_folder(games_dir: str, titles: list[str], torrents: list[dict]) -> list[dict]:
    """
    What is in the top level of the PC games folder that no game in GameVault
    matches. Hidden entries and the library folders are left out. Each entry:
    {"name", "title", "extra" (an add-on, not a game), "hash" (its torrent, or
    ""), "done" (that torrent has finished; True without one), "path"}.

    Only the top level is listed, never the contents: a game folder holds
    thousands of files and the sizes are asked for only where they are shown.
    """
    by_name = {}

    for torrent in torrents:
        for key in (os.path.basename(str(torrent.get("content_path", "")).rstrip("/")), str(torrent.get("name", ""))):
            if key:
                by_name.setdefault(key, torrent)

    found = []

    try:
        entries = sorted(os.scandir(games_dir), key=lambda e: e.name.lower())
    except OSError:
        return []

    for entry in entries:
        name = entry.name

        if name.startswith(".") or name.lower() in LIBRARY_FOLDERS or entry.is_symlink():
            continue

        if any(pc_library.matches(title, name) for title in titles):
            continue

        torrent = by_name.get(name)

        found.append({
            "name": name,
            "title": pc_title(name),
            "extra": is_extra(name),
            "hash": str((torrent or {}).get("hash", "")).lower(),
            "done": torrent is None or float(torrent.get("progress", 0) or 0) >= 1.0,
            "path": entry.path,
        })

    return found


def metadata_problems(title: str, raw: dict) -> tuple[bool, list[str]]:
    """
    (ready, problems) for a game as GameVault returns it, checked against the
    title the bot gave it. Fields the answer does not have count as unknown and
    never as a problem. "Ready" is whether GameVault has finished matching
    metadata: a provider matched, or the answer cannot tell.
    """
    if "metadata" not in raw:
        return True, []

    metadata = raw.get("metadata")
    providers = raw.get("provider_metadata")

    if not isinstance(metadata, dict):
        return False, ["GameVault has no metadata for it"]

    problems = []

    if isinstance(providers, list) and not providers:
        problems.append("no metadata provider found a match")

    if "cover" in metadata and not metadata.get("cover"):
        problems.append("no cover image")

    found = str(metadata.get("title") or "").strip()

    if found and resemblance(title, found) < RESEMBLES:
        problems.append(f"matched as \"{found}\"")

    ready = not (isinstance(providers, list) and not providers)

    return ready, problems


def older_versions(names: list[str], new_name: str) -> list[str]:
    """
    The archives among `names` that are a lower version of the game than
    `new_name`. Only like is compared with like: a version with a version
    of the same length, a build with a build. A name without a version or
    build, a date-style version and anything that is not an archive are
    never listed, so unclear cases stay.
    """
    found, builds = versions.versions_in(new_name)
    real = [v for v in found if v not in versions.PLACEHOLDERS]

    if real:
        top, kind = max(real), "version"
    elif builds:
        top, kind = (max(builds),), "build"
    else:
        return []

    older = []

    for name in names:
        if name == new_name or os.path.splitext(name)[1].lower() not in FORMATS:
            continue

        have, have_builds = versions.versions_in(name)

        if kind == "version":
            lower = bool(have) and versions.comparable(max(have), top) and max(have) < top
        else:
            lower = not have and bool(have_builds) and max(have_builds) < top[0]

        if lower:
            older.append(name)

    return older


def progress_text(done: int, total: int, seconds: float) -> str:
    """
    The progress message of a running pack: a bar, the bytes written, the
    speed and the time left. `done` is the size of the archive so far;
    with compression that is below the source size, so 99 % is the most
    it shows until the pack has finished.
    """
    percent = min(99, int(done * 100 / total)) if total > 0 else 0
    filled = percent // 10
    bar = theme.USAGE_HEALTHY_BLOCK * filled + theme.USAGE_EMPTY_BLOCK * (10 - filled)
    text = f"{bar} {percent}%\n{format_bytes(done)} of {format_bytes(total)}"

    if done > 0 and seconds >= 5:
        speed = done / seconds
        text += f" at {format_bytes(speed)}/s"

        if total > done:
            text += f", about {format_compact_duration((total - done) / speed)} left"

    return text


def build(source: Path, target: Path, compress: bool = False) -> None:
    """
    Write `target` (a path ending in .7z, .zip or .tar, plus PARTIAL)
    from `source`. Without `compress` files are stored as they are:
    games are already compressed and it is much faster.
    """
    kind = Path(str(target)[: -len(PARTIAL)] if str(target).endswith(PARTIAL) else target).suffix.lower()

    if kind == ".zip":
        method = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED

        with zipfile.ZipFile(target, "w", compression=method, allowZip64=True) as archive:
            for path, name in _members(source):
                archive.write(path, name)
    elif kind == ".tar":
        with tarfile.open(target, "w") as archive:
            for path, name in _members(source):
                archive.add(path, arcname=name, recursive=False)
    elif kind == ".7z":
        program = find_7z()

        if program is None:
            raise RepackageError("7-Zip is not installed in the bot's container.")

        level = "-mx=5" if compress else "-mx=0"

        # The files are listed one per line, so the same files go in as
        # for zip and tar (no links) and odd names are never read as
        # wildcards (-spd).
        with tempfile.NamedTemporaryFile("w", suffix=".lst", delete=False, encoding="utf-8") as listing:
            for _path, name in _members(source):
                listing.write(name + "\n")

        try:
            done = subprocess.run(
                [program, "a", "-t7z", level, "-bd", "-y", "-spd", str(target), "@" + listing.name],
                cwd=str(source.parent),
                capture_output=True,
                text=True,
            )
        finally:
            os.unlink(listing.name)

        if done.returncode != 0:
            raise RepackageError(f"7-Zip failed (exit {done.returncode}).")
    else:
        raise RepackageError(f"Cannot make a {kind or 'file without an extension'}.")


def verify(target: Path, files: int, size: int) -> None:
    """Raise unless the archive holds every file at its full size."""
    kind = Path(str(target)[: -len(PARTIAL)] if str(target).endswith(PARTIAL) else target).suffix.lower()

    if kind == ".zip":
        with zipfile.ZipFile(target) as archive:
            infos = [i for i in archive.infolist() if not i.is_dir()]
            found, total = len(infos), sum(i.file_size for i in infos)
    elif kind == ".tar":
        with tarfile.open(target) as archive:
            infos = [m for m in archive.getmembers() if m.isfile()]
            found, total = len(infos), sum(m.size for m in infos)
    elif kind == ".7z":
        program = find_7z()
        tested = subprocess.run([program, "t", "-bd", str(target)], capture_output=True, text=True)

        if tested.returncode != 0:
            raise RepackageError("The 7z archive did not pass its own test.")

        listed = subprocess.run([program, "l", "-slt", "-bd", str(target)], capture_output=True, text=True).stdout
        # After the header's "----------" every entry is a block of "Key = value" lines.
        body = listed.split("\n----------\n", 1)[-1]
        found = total = 0

        for block in body.split("\n\n"):
            # Folders say so in "Folder = +" (7-Zip before 21) or "Attributes = D...".
            if "Path = " not in block or "Folder = +" in block or re.search(r"^Attributes = D", block, re.M):
                continue

            match = re.search(r"^Size = (\d+)$", block, re.M)
            found += 1
            total += int(match.group(1)) if match else 0
    else:
        raise RepackageError("Unknown archive type.")

    if found != files or total != size:
        raise RepackageError(
            f"The archive holds {found} file(s) and {total} bytes, the download has {files} and {size}."
        )
