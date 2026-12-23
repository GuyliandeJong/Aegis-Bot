"""Removes the replies of the computer commands after a while."""

import asyncio

import discord

from utils.logger import logger


# Seconds a finished reply stays in the channel.
REPLY_SECONDS = 120

# Keeps the running removals alive until they are done.
_removals: set[asyncio.Task] = set()


async def delete(message) -> None:
    """Delete a message; one that is already gone is fine."""
    try:
        await message.delete()
    except discord.NotFound:
        pass
    except discord.HTTPException as ex:
        logger.warning("[WOL] Could not remove a reply: %s", ex)


async def _wait_and_delete(message) -> None:
    await asyncio.sleep(REPLY_SECONDS)
    await delete(message)


def remove_later(message) -> None:
    """Delete a message after REPLY_SECONDS, without waiting for it."""
    task = asyncio.create_task(_wait_and_delete(message))
    _removals.add(task)
    task.add_done_callback(_removals.discard)
