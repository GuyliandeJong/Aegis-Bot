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

import asyncio
import fnmatch
import os
import re
import secrets
import time
from urllib.parse import quote

import aiohttp

from config.paths import CONFIG_DIR, DATA_DIR
from utils.logger import logger


REQUEST_FILE = DATA_DIR / "update_request"

# The branches the server accepts, one name or pattern per line, written
# by scripts/install_update_service.sh. A pattern may use * (feature/*).
# Only used to suggest branches: the host script checks its own
# root-owned list, whatever this file says.
BRANCHES_FILE = DATA_DIR / "update_branches"

# The project's own repository, read only to see which branches exist on
# origin (the host script refreshes them with every update).
GIT_DIR = CONFIG_DIR.parent / ".git"

# The branches on GitHub, asked from its public API (no key, nothing
# about the server is sent) so a branch pushed a minute ago is suggested
# without a fetch on the server. The answer is kept for LIVE_TTL seconds
# and refreshed in the background: Discord gives autocomplete 3 seconds.
GITHUB_API = "https://api.github.com"
LIVE_TTL = 120

# How long the first suggestion waits for a refresh.
FRESH_WAIT = 2.0

# Branches already merged into the base branch are left out of the
# suggestions. GitHub's compare endpoint says it per branch (ahead_by 0),
# so the answers are kept: a merged branch for an hour, an open one for
# ten minutes, and at most MERGED_PER_REFRESH are asked per refresh, to
# stay far below the 60 unauthenticated requests per hour.
BASE_BRANCH = "main"
MERGED_TTL = 3600
OPEN_TTL = 600
MERGED_PER_REFRESH = 10

_live: dict = {"names": [], "times": {}, "merged": set(), "time": 0.0, "running": False}
_merged_cache: dict[str, tuple[float, bool]] = {}
_tasks: set[asyncio.Task] = set()

_GITHUB_URL = re.compile(
    r"^(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)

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


def github_repo() -> tuple[str, str] | None:
    """(owner, name) of origin when it is on github.com, else None."""
    try:
        lines = (GIT_DIR / "config").read_text(errors="ignore").splitlines()
    except OSError:
        return None

    in_origin = False

    for line in lines:
        line = line.strip()

        if line.startswith("["):
            in_origin = line.replace(" ", "") == '[remote"origin"]'
        elif in_origin and line.startswith("url"):
            match = _GITHUB_URL.match(line.partition("=")[2].strip())

            if match:
                return match.group(1), match.group(2)

    return None


async def _github_get(owner: str, repo: str, path: str, params: dict):
    """One GET against the GitHub API; raises on anything but HTTP 200."""
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=6),
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "aegis-bot",
        },
    ) as session:
        async with session.get(
            f"{GITHUB_API}/repos/{owner}/{repo}/{path}",
            params=params,
        ) as response:
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status}")

            return await response.json()


async def _fetch_branches(owner: str, repo: str) -> list[str]:
    """Branch names from the GitHub API (the first 100). Raises on errors."""
    data = await _github_get(owner, repo, "branches", {"per_page": "100"})

    return [
        item["name"]
        for item in data
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    ]


async def _fetch_activity(owner: str, repo: str) -> dict[str, str]:
    """
    When each branch last saw activity (a push, a new branch, a merge):
    the newest of the last 100 events of the repository's activity feed,
    as {name: ISO time}. Branches older than that feed are missing.
    """
    data = await _github_get(owner, repo, "activity", {"per_page": "100"})
    prefix = "refs/heads/"
    times: dict[str, str] = {}

    for item in data:
        if not isinstance(item, dict):
            continue

        ref = item.get("ref")
        stamp = item.get("timestamp")

        if (
            isinstance(ref, str)
            and ref.startswith(prefix)
            and isinstance(stamp, str)
            and item.get("activity_type") != "branch_deletion"
            and stamp > times.get(ref[len(prefix):], "")
        ):
            times[ref[len(prefix):]] = stamp

    return times


async def _fetch_ahead(owner: str, repo: str, base: str, name: str) -> int:
    """How many commits `name` has that `base` does not; 0 means merged."""
    data = await _github_get(owner, repo, f"compare/{base}...{quote(name, safe='/')}", {})
    ahead = data.get("ahead_by") if isinstance(data, dict) else None

    if not isinstance(ahead, int):
        raise RuntimeError("unexpected answer")

    return ahead


async def _merged_names(repo: tuple[str, str], names: list[str]) -> set[str]:
    """The branches among `names` that are merged into BASE_BRANCH."""
    if BASE_BRANCH not in names:
        return set()

    now = time.time()
    asked = 0

    for name in names:
        if name == BASE_BRANCH:
            continue

        cached = _merged_cache.get(name)

        if cached and now - cached[0] < (MERGED_TTL if cached[1] else OPEN_TTL):
            continue

        if asked >= MERGED_PER_REFRESH:
            break

        asked += 1

        try:
            ahead = await _fetch_ahead(*repo, BASE_BRANCH, name)
        except Exception as ex:
            # Most likely the rate limit: stop, and show what is not known.
            logger.warning("[update] Merged state of %s from GitHub failed: %s", name, ex)
            break

        _merged_cache[name] = (now, ahead == 0)

    for gone in set(_merged_cache) - set(names):
        del _merged_cache[gone]

    return {name for name in names if _merged_cache.get(name, (0.0, False))[1]}


async def refresh_branches() -> None:
    """
    Ask GitHub for the branches and when each last changed. A failure
    keeps the last answer; the time is stored either way, so a failing
    lookup is not repeated at once. Without the activity, the branches
    are still listed, just not ordered by date.
    """
    repo = github_repo()

    if repo is None:
        return

    try:
        names = await _fetch_branches(*repo)
    except Exception as ex:
        logger.warning("[update] Branch list from GitHub failed: %s", ex)
        names = None

    try:
        times = await _fetch_activity(*repo) if names is not None else None
    except Exception as ex:
        logger.warning("[update] Branch activity from GitHub failed: %s", ex)
        times = {}

    merged: set[str] | None = None

    if names is not None:
        try:
            merged = await _merged_names(repo, names)
        except Exception as ex:
            logger.warning("[update] Merged branches from GitHub failed: %s", ex)

    _live["time"] = time.time()

    if names is not None:
        _live["names"] = sorted({n for n in names if valid_branch(n)})
        _live["times"] = times or {}

        if merged is not None:
            _live["merged"] = merged


def _start_refresh() -> asyncio.Task | None:
    """
    Start a refresh when the last one is old; the running one when there
    is one; None when the answer is fresh or there is no GitHub origin.
    """
    if _live["running"]:
        return _live.get("task")

    if time.time() - _live["time"] < LIVE_TTL or github_repo() is None:
        return None

    async def run() -> None:
        try:
            await refresh_branches()
        finally:
            _live["running"] = False

    # Marked before the task starts, so a second call does not start another.
    _live["running"] = True
    task = asyncio.create_task(run())
    _live["task"] = task
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    return task


def refresh_soon() -> None:
    """Start a refresh in the background when the last one is old."""
    _start_refresh()


async def refresh_fresh(timeout: float | None = None) -> None:
    """
    Refresh when the answer is old and wait for it, so the first
    suggestion after a pause is current. A slow GitHub does not hold
    the reply: Discord allows autocomplete three seconds, and the
    refresh goes on in the background for the next one.
    """
    task = _start_refresh()

    if task is not None:
        await asyncio.wait({task}, timeout=FRESH_WAIT if timeout is None else timeout)


def origin_branches() -> list[str]:
    """
    Branch names on origin: GitHub's answer when there is one, else the
    repository's own files (refreshed with every update).
    """
    if _live["names"]:
        return list(_live["names"])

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
    branches on origin that match one of its patterns and are not merged
    into main yet, newest first.
    """
    patterns = allowed_patterns()
    names = [p for p in patterns if "*" not in p and valid_branch(p)]
    wildcards = [p for p in patterns if "*" in p]
    # A branch that is merged into main is done: not suggested again.
    merged = _live["merged"]
    matching = [
        name
        for name in origin_branches()
        if name not in names
        and name not in merged
        and any(fnmatch.fnmatchcase(name, p) for p in wildcards)
    ]

    # Newest activity first; branches without a date follow, by name.
    times = _live["times"]
    dated = sorted((n for n in matching if n in times), key=lambda n: times[n], reverse=True)
    undated = sorted(n for n in matching if n not in times)

    return names + dated + undated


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
