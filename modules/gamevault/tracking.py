"""
Which GameVault games are checked for newer versions, and what was found.

A game is tracked when:
- you pinned it (/gamevault track), or
- its play state for GAMEVAULT_TRACK_USER is one of GAMEVAULT_TRACK_STATES
  (by default playing, infinite and paused), unless
- you muted it (/gamevault untrack), which always wins.

With GAMEVAULT_TRACK_USER empty only pinned games are tracked, so a
fresh setup searches for a handful of games, not the whole library.

The state file keeps the pins and mutes, which releases were announced
(so each is announced once) and the torrents the bot added for an update.
"""

import json
import os
import time

from config.paths import DATA_DIR
from utils.logger import logger


STATE_FILE = DATA_DIR / "gamevault_tracking.json"

# One string: the settings check reads a quoted NAME_LIKE_THIS as a setting.
DEFAULT_STATES = "PLAYING,INFINITE,ABORTED_TEMPORARY".split(",")


def _empty() -> dict:
    # "offered": hashes the bot offered to repackage; "repackaged":
    # {hash: {"status", ...}} for every download it packed or failed on.
    # "new_since": when new-game detection was switched on (only downloads
    # that finish after it are looked at); "skipped": hashes of finished
    # downloads that are already in GameVault or were passed over;
    # "packed": [{"title", "time"}] for the games the bot packed (so the
    # library alert does not announce them a second time); "pack_now": when
    # the packing window was last overridden (0: never); "meta": [{"archive",
    # "title", "since"}] new games whose GameVault metadata is still to be checked.
    return {
        "modes": {}, "games": {}, "last_run": 0, "offered": [], "repackaged": {},
        "new_since": 0, "skipped": [], "packed": [], "pack_now": 0, "meta": [],
    }


def load() -> dict:
    state = _empty()

    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text())

            if isinstance(data, dict):
                state.update({k: v for k, v in data.items() if k in state})
    except Exception as ex:
        logger.error("[GameVault] Failed to load the tracking state: %s", ex)

    return state


def save(state: dict) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = STATE_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=4))
        temporary.replace(STATE_FILE)
    except Exception as ex:
        logger.error("[GameVault] Failed to save the tracking state: %s", ex)


def track_user() -> str:
    return os.getenv("GAMEVAULT_TRACK_USER", "").strip()


def track_states() -> set[str]:
    raw = os.getenv("GAMEVAULT_TRACK_STATES", "").strip()
    names = [part.strip().upper() for part in raw.split(",") if part.strip()]

    return set(names or DEFAULT_STATES)


def set_mode(state: dict, key: str, mode: str | None) -> None:
    """Pin ("pinned"), mute ("ignored") or clear (None) one game."""
    if mode is None:
        state["modes"].pop(key, None)
    else:
        state["modes"][key] = mode


def tracked(entries: dict, progresses: list[dict], state: dict) -> dict[str, str]:
    """
    {key: why} for the games to check. `entries` is the library grouped
    by game (update_engine.group_library) and `progresses` the rows of
    GameVault's progress list: {"user": name, "game_id": id, "state": s}.
    """
    user = track_user().lower()
    wanted = track_states()
    by_game = {}

    for key, entry in entries.items():
        for game_id in entry["ids"]:
            by_game[game_id] = key

    result = {}

    if user:
        for row in progresses:
            if str(row.get("user", "")).lower() != user:
                continue

            key = by_game.get(row.get("game_id"))
            row_state = str(row.get("state", "")).upper()

            if key and row_state in wanted:
                result[key] = row_state.lower().replace("_", " ")

    for key, mode in state["modes"].items():
        if key not in entries:
            continue

        if mode == "pinned":
            result[key] = "pinned"
        elif mode == "ignored":
            result.pop(key, None)

    return result


def announced(state: dict, key: str) -> set[str]:
    return set(state["games"].get(key, {}).get("announced", []))


def mark_announced(state: dict, key: str, release_key: str, title: str = "") -> None:
    game = state["games"].setdefault(key, {})
    seen = game.setdefault("announced", [])

    # A download that finishes after this is probably the update.
    game["announced_at"] = int(time.time())

    if title:
        game["title"] = title

    if release_key not in seen:
        seen.append(release_key)

    # Keep the file small: the newest 50 per game are plenty.
    del seen[:-50]


def mark_downloaded(state: dict, key: str, info: dict) -> None:
    """Remember a torrent the bot added for an update, by its hash."""
    game = state["games"].setdefault(key, {})
    game.setdefault("downloads", {})[str(info["hash"]).lower()] = info


PACKED_HOURS = 48


def mark_packed(state: dict, title: str) -> None:
    """Remember that the bot packed `title`, so the library alert leaves it out."""
    state["packed"].append({"title": str(title), "time": int(time.time())})
    del state["packed"][:-100]


def recently_packed(state: dict) -> list[str]:
    """Titles the bot packed in the last PACKED_HOURS hours."""
    since = time.time() - PACKED_HOURS * 3600

    return [p["title"] for p in state["packed"] if p.get("time", 0) >= since]
