"""
Removes the replies to commands once nobody needs them any more.

Every reply to a slash command, and every message a button press posts, is
deleted COMMAND_REPLY_MINUTES after the bot last changed it. A reply that is
still in use stays: its buttons work, a download is reporting its progress in
it, or the command is still running. The time starts when that ends.

The alert channel and the channel for downloads are a history: every message
in them stays.

Only answers to a person are handled here. Alerts, summaries and other
messages the bot posts by itself are not replies and are never touched.

Public replies are recorded on disk, so a restart does not leave them behind.
Private ones ("Only you can see this") can only be deleted with the token of
their command, which Discord accepts for fifteen minutes and which is gone
after a restart; those that are missed stay until they are dismissed.
"""

import asyncio
import json
import time

import discord

from config.paths import DATA_DIR
from utils import env, open_messages
from utils.logger import logger


STATE_FILE = DATA_DIR / "command_replies.json"

# The settings that name the channels where every message stays.
HISTORY_CHANNELS = ("ALERT_CHANNEL_ID", "TORRENT_CHANNEL_ID")

# How often the replies are looked at.
SWEEP_SECONDS = 5

# Discord gives a command this long to fill in its "thinking..." reply.
THINKING_SECONDS = 15 * 60

# {message id: {"channel_id", "due", "added", "thinking", "command", "interaction"}};
# "command" is the id of the interaction it answers; "interaction" is only set
# for a private reply.
_replies: dict[int, dict] | None = None

# Messages that stay although they are replies.
_kept: set[int] = set()

# Commands that are still running, by the id of their interaction, and when
# they started.
_running: dict[int, float] = {}

_task: asyncio.Task | None = None


def delay() -> int:
    """Seconds a finished reply stays; 0 keeps every reply."""
    return env.number("COMMAND_REPLY_MINUTES", 2, low=0, high=1440) * 60


def _stays_in(channel_id) -> bool:
    """Whether this is a channel where nothing is removed."""
    return bool(channel_id) and channel_id in {env.number(name, 0) for name in HISTORY_CHANNELS}


def _load() -> dict[int, dict]:
    global _replies

    if _replies is not None:
        return _replies

    _replies = {}

    if STATE_FILE.exists():
        try:
            for message_id, entry in json.loads(STATE_FILE.read_text()).items():
                _replies[int(message_id)] = {
                    "channel_id": int(entry["channel_id"]),
                    "due": float(entry["due"]),
                    "added": float(entry["added"]),
                    "thinking": False,
                    "command": None,
                    "interaction": None,
                }
        except Exception as ex:
            logger.error("[Replies] Failed to load %s: %s", STATE_FILE, ex)

    return _replies


def _save() -> None:
    temporary = STATE_FILE.with_suffix(".tmp")
    public = {
        str(message_id): {key: entry[key] for key in ("channel_id", "due", "added")}
        for message_id, entry in _load().items()
        if entry["interaction"] is None
    }

    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(public))
        temporary.replace(STATE_FILE)
    except Exception as ex:
        logger.error("[Replies] Failed to save %s: %s", STATE_FILE, ex)


def track(message, interaction=None, thinking: bool = False) -> None:
    """Remove `message` once it is no longer used. A private one needs its interaction."""
    message_id = getattr(message, "id", None)
    channel_id = getattr(getattr(message, "channel", None), "id", None)

    if not delay() or not message_id or message_id in _kept:
        return

    if _stays_in(channel_id) or (interaction is None and not channel_id):
        return

    now = time.time()
    entry = _load().get(message_id)

    if entry is None:
        _load()[message_id] = {
            "channel_id": channel_id or 0,
            "due": now + delay(),
            "added": now,
            "thinking": thinking,
            "command": getattr(getattr(message, "interaction_metadata", None), "id", None),
            "interaction": interaction,
        }
        _save()
    elif not thinking:
        touch(message_id)


def touch(message_id: int) -> None:
    """Start the time of a tracked reply again, because it changed."""
    entry = _load().get(message_id)

    if entry is not None:
        entry["due"] = time.time() + delay()
        entry["thinking"] = False


def forget(message_id: int) -> None:
    if _load().pop(message_id, None) is not None:
        _save()


def keep(message) -> None:
    """Leave this reply in the channel."""
    message_id = getattr(message, "id", None)

    if message_id:
        _kept.add(message_id)
        forget(message_id)


def release(message) -> None:
    """Undo keep()."""
    _kept.discard(getattr(message, "id", None))
    track(message)


def _in_use(message_id: int, entry: dict) -> bool:
    if open_messages.in_use(message_id):
        return True

    # A command that failed never reports that it is done, so its reply is
    # only waited for as long as Discord lets it be filled in.
    working = entry["thinking"] or entry["command"] in _running
    return working and time.time() - entry["added"] < THINKING_SECONDS


async def delete(message) -> None:
    """Delete a message now; one that is already gone is fine."""
    try:
        await message.delete()
    except discord.NotFound:
        pass
    except discord.HTTPException as ex:
        logger.warning("[Replies] Could not remove a message: %s", ex)


async def _remove(bot, message_id: int, entry: dict) -> None:
    interaction = entry["interaction"]

    try:
        if interaction is not None:
            if not interaction.is_expired():
                await interaction.delete_original_response()
            return

        channel = bot.get_channel(entry["channel_id"]) or await bot.fetch_channel(entry["channel_id"])
        await channel.get_partial_message(message_id).delete()
    except discord.NotFound:
        pass
    except Exception as ex:
        logger.warning("[Replies] Could not remove a reply: %s", ex)


async def sweep(bot) -> None:
    """Delete the replies whose time is up."""
    if not delay():
        return

    for message_id, entry in list(_load().items()):
        if _in_use(message_id, entry):
            entry["due"] = time.time() + delay()
        elif entry["due"] <= time.time():
            forget(message_id)
            await _remove(bot, message_id, entry)


async def _run(bot) -> None:
    while True:
        try:
            await sweep(bot)
        except Exception:
            logger.exception("[Replies] Removing old replies failed")

        await asyncio.sleep(SWEEP_SECONDS)


def start(bot) -> None:
    """
    Start removing replies. Called once, before open_messages.expire_all():
    a reply cut off by the restart that says what to do about it (a download
    that stopped half-way) stays.
    """
    global _task

    for message_id, entry in list(_load().items()):
        if open_messages.has_own_note(message_id) or _stays_in(entry["channel_id"]):
            forget(message_id)

    if _task is None:
        _task = asyncio.create_task(_run(bot))


def listen(bot) -> None:
    """Notice the replies the bot sends and changes."""

    async def on_message(message) -> None:
        # Discord marks a message that answers a command or a button. The
        # private ones are not announced.
        if (
            bot.user is not None
            and message.author.id == bot.user.id
            and message.interaction_metadata is not None
        ):
            track(message, thinking=message.flags.loading)

    async def on_raw_message_edit(payload) -> None:
        touch(payload.message_id)

    async def on_raw_message_delete(payload) -> None:
        forget(payload.message_id)

    async def on_interaction(interaction) -> None:
        if interaction.type is discord.InteractionType.component and interaction.message is not None:
            touch(interaction.message.id)

        if interaction.type is discord.InteractionType.application_command:
            started = time.time() - THINKING_SECONDS

            for command_id in [i for i, at in _running.items() if at < started]:
                del _running[command_id]

            _running[interaction.id] = time.time()

    async def on_app_command_completion(interaction, command) -> None:
        _running.pop(interaction.id, None)

        if not delay():
            return

        try:
            message = await interaction.original_response()
        except discord.HTTPException:
            # No reply, or it is already gone.
            return
        except discord.ClientException:
            return

        open_messages.attach(message)
        track(message, interaction if message.flags.ephemeral else None)

    for listener in (
        on_message,
        on_raw_message_edit,
        on_raw_message_delete,
        on_interaction,
        on_app_command_completion,
    ):
        bot.add_listener(listener)
