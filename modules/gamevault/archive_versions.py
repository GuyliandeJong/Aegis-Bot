"""
Looks for a game's real version in the names inside its archive.

A packed game keeps the folder it was downloaded in, and that folder is
usually the release name ("Armored.Core.VI.v1.07.1-GROUP"). So a game packed
with "(v1.0.0)" because nobody knew the version often still names it inside.
Only the list of names is read, never the files, and nothing is changed.
"""

import os
import re
import subprocess
import tarfile
import zipfile

from modules.gamevault import repackage, versions

# Names read per archive; a game folder can hold hundreds of thousands.
LIMIT = 5000
TIMEOUT = 90

INSTALLER = re.compile(r"(?i)^setup.*\.exe$")


def member_names(path: str, limit: int = LIMIT) -> list[str] | None:
    """
    The names inside an archive (at most `limit`), or None when they cannot
    be read: not an archive, 7-Zip is missing for a .7z, or it took too long.
    """
    kind = os.path.splitext(path)[1].lower()

    try:
        if kind == ".zip":
            with zipfile.ZipFile(path) as archive:
                return archive.namelist()[:limit]

        if kind == ".tar":
            with tarfile.open(path) as archive:
                names = []

                for member in archive:
                    names.append(member.name)

                    if len(names) >= limit:
                        break

                return names

        if kind in (".7z", ".rar", ".iso"):
            program = repackage.find_7z()

            if program is None:
                return None

            done = subprocess.run(
                [program, "l", "-slt", "-ba", "-bd", path], capture_output=True, text=True, timeout=TIMEOUT
            )

            if done.returncode not in (0, 1):
                return None

            names = [line[7:] for line in done.stdout.splitlines() if line.startswith("Path = ")]

            return names[:limit]
    except (OSError, ValueError, zipfile.BadZipFile, tarfile.TarError, subprocess.TimeoutExpired):
        return None

    return None


def hints(names: list[str]) -> list[dict]:
    """
    The versions the names inside an archive carry, best first: the folders
    at the top, then the setup files. Each is {"label": "v1.07.1", "tag":
    "v1.07.1", "where": the name it was read from}. The placeholders
    (1.0, 1.0.0) are not versions and never listed.
    """
    sources = []

    # Only a folder counts as the release name. A file at the top is not:
    # "EPN mods 26.08.25.7z" is a mod, and its ".7" is not a version.
    for name in names:
        parts = [part for part in name.replace("\\", "/").split("/") if part]

        if len(parts) > 1 and parts[0] not in sources:
            sources.append(parts[0])

    for name in names:
        parts = [part for part in name.replace("\\", "/").split("/") if part]

        if parts and len(parts) <= 3 and INSTALLER.match(parts[-1]) and parts[-1] not in sources:
            sources.append(parts[-1])

    found: list[dict] = []

    for source in sources:
        text = os.path.splitext(source)[0] if INSTALLER.match(source) else source
        numbers, builds = versions.versions_in(text)
        real = [v for v in numbers if v not in versions.PLACEHOLDERS]
        labels = []

        if real:
            # The text as written: "1.07.1", not the numbers (1, 7, 1).
            top = max(real)
            written = next(
                match.group(1)
                for match in versions.VERSION.finditer(text)
                if tuple(int(part) for part in match.group(1).split(".")) == top
            )
            labels = ["v" + written]

        if not real and builds:
            labels = [f"build {max(builds)}"]

        for label in labels:
            if all(label != known["label"] for known in found):
                found.append({"label": label, "tag": repackage.version_tag(label), "where": source})

    return found


def suggest(name: str, tag: str) -> str:
    """
    The file name with the version replaced, as repackaging would name it.
    A name without a version gets one in front of its type tag, where the
    convention puts it.
    """
    stem, ext = os.path.splitext(name)

    if not re.search(r"\(v[^)]+\)", stem):
        tagged = re.search(r"\([WL]_[A-Z]+\)", stem)

        if tagged:
            return f"{stem[: tagged.start()]}({tag}) {stem[tagged.start():]}{ext}"

    return repackage.new_name(name, "", tag, ext)
