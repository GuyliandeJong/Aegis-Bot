"""
Which alerts in the alert channel are about a problem that is still open,
and which messages go when "Seen" is pressed.

An alert sent with a `problem` key (see NotificationService) is remembered
here until its recovery comes, so the recovery can change that message
instead of posting a second one. Kept in data/open_alerts.json, because a
problem can outlast a restart. This module does not talk to Discord.
"""

import json
import time

from config.paths import DATA_DIR
from core import activity_log
from utils.logger import logger


STATE_FILE = DATA_DIR / "open_alerts.json"

# The oldest entries are dropped above this.
MAX_ENTRIES = 200

_state: dict | None = None


def _load() -> dict:
    global _state

    if _state is not None:
        return _state

    _state = {"problems": {}, "pings": {}}

    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text())

            for name in _state:
                if isinstance(data.get(name), dict):
                    _state[name] = data[name]
        except Exception as ex:
            logger.error("[OpenAlerts] Failed to load %s: %s", STATE_FILE, ex)

    return _state


def _save() -> None:
    state = _load()

    for entries in state.values():
        while len(entries) > MAX_ENTRIES:
            entries.pop(next(iter(entries)))

    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = STATE_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, indent=4))
        temporary.replace(STATE_FILE)
    except Exception as ex:
        logger.error("[OpenAlerts] Failed to save %s: %s", STATE_FILE, ex)


def get(problem: str) -> dict | None:
    return _load()["problems"].get(problem)


def opened(problem: str, level: str, title: str, text: str, message_id=None, channel_id=None) -> None:
    """
    An alert about `problem` was posted, or held when there is no message.

    A problem that was open already keeps its start and whether it was
    ever critical; a held alert also keeps the message that is shown.
    """
    problems = _load()["problems"]
    before = problems.pop(problem, None) or {}
    problems[problem] = {
        "since": before.get("since") or int(time.time()),
        "critical": level == "critical" or before.get("critical", False),
        "title": title if message_id else before.get("title") or title,
        "text": text if message_id else before.get("text") or text,
        "message": message_id or before.get("message"),
        "channel": channel_id if message_id else before.get("channel"),
    }
    _save()


def close(*problems: str) -> bool:
    """The recovery came. Returns whether any of the problems was open."""
    known = _load()["problems"]
    found = any([known.pop(problem, None) for problem in problems])

    if found:
        _save()

    return found


def drop(problem: str) -> None:
    """
    No recovery will come, for example because the container was removed.
    A later problem with the same key is a new one, also in the history.
    """
    if close(problem):
        activity_log.record("alert_dropped", problem=problem)


def link(alert_id: int, ping_id: int) -> None:
    """Pressing Seen on either of these messages removes both."""
    _load()["pings"][str(alert_id)] = ping_id
    _save()


def seen(message_id: int) -> list[int]:
    """
    This message is being removed. Its problem stays open without a
    message, so the recovery is posted as a new one. Returns the other
    messages to remove with it.
    """
    state = _load()

    for entry in state["problems"].values():
        if entry.get("message") == message_id:
            entry["message"] = None

    linked = []

    for alert_id, ping_id in list(state["pings"].items()):
        if message_id in (int(alert_id), ping_id):
            linked.append(ping_id if message_id == int(alert_id) else int(alert_id))
            del state["pings"][alert_id]

    _save()

    return linked
