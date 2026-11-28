"""
The request /bot update leaves for the host script that updates and
restarts the bot.

The bot runs in a container and cannot run commands on the server. It
writes a small request file in its data folder instead; a systemd path
unit on the host (scripts/install_update_service.sh) notices the file
at once, with no polling, and runs scripts/update_host.sh as the server's
own user. The file holds plain "key=value" lines:

    id=<unique id>
    branch=<branch name>
    time=<epoch seconds>
    by=<Discord user id>

The host script checks every value again, so a damaged or old file
does nothing. Treat this file as written by an attacker: the script that
reads it is a root-owned copy with root-owned settings, and refuses to
run while the container could write to the project folder.
"""

import fnmatch
import os
import re
import secrets
import time

from config.paths import CONFIG_DIR, DATA_DIR


REQUEST_FILE = DATA_DIR / "update_request"

# The branches the server accepts, one name or pattern per line, written
# by scripts/install_update_service.sh. A pattern may use * (feature/*).
# Only used to suggest branches: the host script checks its own
# root-owned list, whatever this file says.
BRANCHES_FILE = DATA_DIR / "update_branches"

# The project's own repository, read only to see which branches exist on
# origin (the host script refreshes them with every update).
GIT_DIR = CONFIG_DIR.parent / ".git"

# The same rule as scripts/update_host.sh: a plain git branch name.
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/*-]{0,99}$")


def enabled() -> bool:
    """REMOTE_UPDATE is on: the host service is installed (see docs)."""
    value = os.getenv("REMOTE_UPDATE", "false")
    return value.strip().lower() in {"1", "true", "yes", "on"}


def valid_branch(name: str) -> bool:
    return bool(
        _BRANCH.match(name or "")
        and ".." not in name
        and not name.endswith(("/", ".lock", "."))
        and "//" not in name
    )


def allowed_patterns() -> list[str]:
    """The names and patterns the server accepts; empty without the file."""
    try:
        lines = BRANCHES_FILE.read_text(errors="ignore").splitlines()
    except OSError:
        return []

    patterns: list[str] = []

    for line in lines[:200]:
        pattern = line.strip()

        if _PATTERN.match(pattern) and ".." not in pattern and pattern not in patterns:
            patterns.append(pattern)

    return patterns


def origin_branches() -> list[str]:
    """Branch names the repository knows on origin, from its own files."""
    prefix = "refs/remotes/origin/"
    names: set[str] = set()
    folder = GIT_DIR / prefix

    try:
        for path in list(folder.rglob("*"))[:2000]:
            if path.is_file():
                names.add(path.relative_to(folder).as_posix())
    except OSError:
        pass

    try:
        for line in (GIT_DIR / "packed-refs").read_text(errors="ignore").splitlines():
            ref = line.partition(" ")[2]

            if ref.startswith(prefix):
                names.add(ref[len(prefix):])
    except OSError:
        pass

    names.discard("HEAD")

    return sorted(name for name in names if valid_branch(name))


def allowed_branches() -> list[str]:
    """
    Branches to suggest: the plain names the server lists, then the
    branches on origin that match one of its patterns.
    """
    patterns = allowed_patterns()
    names = [p for p in patterns if "*" not in p and valid_branch(p)]
    wildcards = [p for p in patterns if "*" in p]

    for name in origin_branches():
        if name not in names and any(fnmatch.fnmatchcase(name, p) for p in wildcards):
            names.append(name)

    return names


def write_request(branch: str, user_id: int) -> str:
    """
    Leave an update request for the host and return its id.

    The file is written in place and closed, which is what the path unit
    reacts to. ValueError for a branch name that is not valid.
    """
    if not valid_branch(branch):
        raise ValueError(f"Not a valid branch name: {branch!r}")

    request_id = f"{int(time.time())}-{secrets.token_hex(4)}"
    REQUEST_FILE.parent.mkdir(parents=True, exist_ok=True)

    with REQUEST_FILE.open("w") as file:
        file.write(
            f"id={request_id}\n"
            f"branch={branch}\n"
            f"time={int(time.time())}\n"
            f"by={int(user_id)}\n"
        )

    # The host user reads it; the container owns the folder.
    os.chmod(REQUEST_FILE, 0o644)

    return request_id
