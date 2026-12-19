"""
The torrent panels (the "Torrent Info" message with its buttons) of torrents
that are still downloading, so they can be deleted when the torrent is done.

A panel is a view that stops answering after a few minutes, so it cannot
notice the end of a long download itself. The torrent monitor does: it calls
remove() with the torrent's hash, and the panels of that torrent go away. The
"Torrent Completed" message says the rest. A panel opened for a torrent that
was already done is never recorded, because somebody is reading it.
`TORRENT_INFO_REMOVE_WHEN_DONE=false` keeps every panel.
"""

import json
import os

import discord

from config.paths import DATA_DIR
from utils.logger import logger


STATE_FILE = DATA_DIR / "torrent_panels.json"

# Older torrents are dropped once the file holds more than this many.
MAX_TORRENTS = 200

_panels: dict[str, list[dict]] | None = None


def enabled() -> bool:
    return os.getenv("TORRENT_INFO_REMOVE_WHEN_DONE", "true").strip().lower() not in {"0", "false", "no", "off"}


def _load() -> dict[str, list[dict]]:
    global _panels

    if _panels is not None:
        return _panels

    _panels = {}

    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text())

            if isinstance(data, dict):
                _panels = {str(k): [e for e in v if isinstance(e, dict)] for k, v in data.items() if isinstance(v, list)}

        except Exception as ex:
            logger.error("[TorrentPanels] Failed to load %s: %s", STATE_FILE, ex)

    return _panels


def _save() -> None:
    temporary = STATE_FILE.with_suffix(".tmp")

    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(_load()))
        temporary.replace(STATE_FILE)
    except Exception as ex:
        logger.error("[TorrentPanels] Failed to save %s: %s", STATE_FILE, ex)


def remember(torrent_hash, message) -> None:
    """Record the panel `message` of a torrent that is still downloading."""
    torrent_hash = str(torrent_hash or "").strip().lower()
    channel_id = getattr(getattr(message, "channel", None), "id", None)
    message_id = getattr(message, "id", None)

    if not torrent_hash or not channel_id or not message_id:
        return

    panels = _load()
    entries = panels.pop(torrent_hash, [])

    if not any(e.get("message_id") == int(message_id) for e in entries):
        entries.append({"channel_id": int(channel_id), "message_id": int(message_id)})

    panels[torrent_hash] = entries

    while len(panels) > MAX_TORRENTS:
        panels.pop(next(iter(panels)))

    _save()


def forget(torrent_hash, message_id) -> None:
    torrent_hash = str(torrent_hash or "").strip().lower()
    panels = _load()
    entries = [e for e in panels.get(torrent_hash, []) if e.get("message_id") != message_id]

    if entries:
        panels[torrent_hash] = entries
    else:
        panels.pop(torrent_hash, None)

    _save()


async def remove(bot, torrent_hash) -> int:
    """Delete the recorded panels of a torrent that is done; how many went."""
    torrent_hash = str(torrent_hash or "").strip().lower()
    entries = _load().pop(torrent_hash, None)

    if not entries:
        return 0

    _save()

    if bot is None or not enabled():
        return 0

    removed = 0

    for entry in entries:
        try:
            channel = bot.get_channel(entry["channel_id"]) or await bot.fetch_channel(entry["channel_id"])
            await channel.get_partial_message(entry["message_id"]).delete()
            removed += 1
        except (discord.NotFound, discord.Forbidden):
            pass
        except Exception as ex:
            logger.warning("[TorrentPanels] A torrent panel could not be deleted: %s", ex)

    return removed
