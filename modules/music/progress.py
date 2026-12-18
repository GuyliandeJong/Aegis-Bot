"""
Progress messages for the music commands.

A command that takes a while (`/music run`, `/music mixes`) hands a
`progress` function to the monitor, which calls it with a short sentence at
each step. The command shows the sentence in its reply, so the reply says
what is happening and not only "thinking". Nothing is shown when there is
no function (the runs a monitor starts by itself).
"""

from collections.abc import Awaitable, Callable

from utils.logger import logger

Progress = Callable[[str], Awaitable[None]] | None


async def say(progress: Progress, text: str) -> None:
    """Show `text` through `progress`; a failing message never stops a run."""
    if progress is None:
        return

    try:
        await progress(text)
    except Exception as ex:
        logger.warning("[Music] A progress message could not be shown: %s", type(ex).__name__)
