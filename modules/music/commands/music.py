"""/music: what the discovery picked, and a run on demand."""

import functools
import time

import discord
from discord import app_commands
from discord.ext import commands

from core.notification_service import NotificationService
from modules.music import discovery
from modules.music.discovery_monitor import DiscoveryMonitor, GIB, _int
from modules.music.listenbrainz_service import ListenBrainzService
from modules.torrents.torrent.approval import is_admin
from utils.formatting import format_bytes
from utils.logger import logger


def guarded(command):
    """Answer something whatever goes wrong in a command."""

    @functools.wraps(command)
    async def wrapper(self, interaction: discord.Interaction, *args, **kwargs):
        try:
            await command(self, interaction, *args, **kwargs)
        except Exception as ex:
            logger.exception("[Music] %s failed: %s", command.__name__, ex)
            message = f"Something went wrong ({type(ex).__name__}). The bot's log has the details."

            try:
                if interaction.response.is_done():
                    await interaction.followup.send(message, ephemeral=True)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
            except Exception:
                logger.exception("[Music] The error could not be reported either.")

    return wrapper


def picks_text(picked: list[dict], now: float, mode: str, albums: int, size: int, shown: int = 10) -> str:
    """The recent picks and what is left of this week's limit."""
    left_albums, left_bytes = discovery.room(picked, now, albums, size)
    head = {
        "true": "Music discovery is on.",
        "dry": "Music discovery is in preview mode: it names picks and downloads nothing (MUSIC_DISCOVERY=true downloads).",
        "false": "Music discovery is off (MUSIC_DISCOVERY).",
    }[mode]
    lines = [head, f"This week: {left_albums} of {albums} albums and {format_bytes(left_bytes)} left.", ""]

    if not picked:
        lines.append("Nothing has been downloaded yet.")

    for pick in reversed(picked[-shown:]):
        because = ", ".join(pick.get("because") or [])
        lines.append(
            f"<t:{int(pick.get('time') or 0)}:d> **{discord.utils.escape_markdown(pick['artist'])}** — "
            f"{discord.utils.escape_markdown(pick['album'])} ({format_bytes(int(pick.get('size') or 0))})"
            + (f", because you play {because}" if because else "")
        )

    return "\n".join(lines)


class MusicCog(commands.Cog):
    """The /music command group."""

    music = app_commands.Group(name="music", description="Music picked for you from your ListenBrainz listening.")

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _monitor(self) -> DiscoveryMonitor:
        return DiscoveryMonitor(NotificationService(self.bot))

    @music.command(name="picks", description="Show the albums picked for you and what is left of this week's limit.")
    @guarded
    async def picks(self, interaction: discord.Interaction):
        monitor = self._monitor()
        text = picks_text(
            monitor.state["picked"],
            time.time(),
            monitor.mode(),
            _int("MUSIC_DISCOVERY_WEEKLY_ALBUMS", 5),
            _int("MUSIC_DISCOVERY_WEEKLY_GB", 10) * GIB,
        )
        await interaction.response.send_message(text, ephemeral=True)

    @music.command(name="run", description="Pick music now instead of waiting for the next run (administrators).")
    @guarded
    async def run(self, interaction: discord.Interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message("Only administrators can do that.", ephemeral=True)
            return

        if not ListenBrainzService().configured:
            await interaction.response.send_message("ListenBrainz is not set up: LISTENBRAINZ_USER and LISTENBRAINZ_TOKEN.", ephemeral=True)
            return

        monitor = self._monitor()

        if monitor.mode() == "false":
            await interaction.response.send_message("Music discovery is off (MUSIC_DISCOVERY=false).", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        outcome = await monitor.run()
        picks = outcome["added"] or outcome["would"]

        if not picks:
            await interaction.followup.send(outcome["note"] or "Nothing was picked.", ephemeral=True)
            return

        verb = "Added" if outcome["added"] else "Would add (preview, nothing downloaded)"
        lines = [f"{verb} {len(picks)} album{'s' if len(picks) != 1 else ''}; the details are in the alert channel."]
        lines += [f"- {discord.utils.escape_markdown(p['artist'])} — {discord.utils.escape_markdown(p['album'])}" for p in picks]
        await interaction.followup.send("\n".join(lines), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(MusicCog(bot))
