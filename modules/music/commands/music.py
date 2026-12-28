"""/music: what the discovery picked, and a run on demand."""

import functools
import time

import discord
from discord import app_commands
from discord.ext import commands

from core.notification_service import NotificationService
from modules.jellyfin.jellyfin_service import JellyfinDownloadError, JellyfinService
from modules.music import discovery, rotation
from modules.music.discovery_monitor import DiscoveryMonitor, GIB
from modules.music.listenbrainz_service import ListenBrainzService
from modules.music.playlist_monitor import PlaylistMonitor
from modules.music.rotation_monitor import due_text
from utils.permissions import is_admin
from utils.formatting import format_bytes
from utils.logger import logger
from utils import env


# Progress messages are shown at most this often (seconds): Discord limits
# how fast a reply can be edited, and a step that lasts a moment is not worth a message.
PROGRESS_GAP = 1.0


def progress_for(interaction: discord.Interaction):
    """A function that shows a step in the reply of a deferred command."""
    last = [0.0]

    async def show(text: str) -> None:
        if time.monotonic() - last[0] < PROGRESS_GAP:
            return

        last[0] = time.monotonic()
        await interaction.edit_original_response(content=text)

    return show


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
                    # The reply may show a step that will never finish.
                    await interaction.edit_original_response(content=message)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
            except Exception:
                logger.exception("[Music] The error could not be reported either.")

    return wrapper


def picks_text(picked: list[dict], now: float, mode: str, albums: int, size: int, shown: int = 10, due=lambda pick: "") -> str:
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
            + (f" · {due(pick)}" if due(pick) else "")
        )

    return "\n".join(lines)


def kept_text(liked: list[dict], by_hand: list[dict]) -> str:
    """The albums you like, with the songs, as many as fit in a message."""
    esc = discord.utils.escape_markdown
    lines = []

    for row in liked:
        songs = ", ".join(esc(s) for s in row["songs"][:8]) + (f" and {len(row['songs']) - 8} more" if len(row["songs"]) > 8 else "")
        what = " · ".join(filter(None, ["the whole album" if row["whole"] else "", songs]))
        lines.append(f"**{esc(row['artist'])}** — {esc(row['album'])}: {what}")

    lines += [f"**{esc(k['artist'])}** — {esc(k['album'])}: kept with /music keep" for k in by_hand]

    if not lines:
        return "Nothing yet. Like an album or a song in your music app, or use /music keep."

    text = f"{len(lines)} album{'s' if len(lines) != 1 else ''} you like or keep:"

    for index, line in enumerate(lines):
        if len(text) + len(line) > 1900:
            return text + f"\n…and {len(lines) - index} more."

        text += "\n" + line

    return text


def mixes_text(outcome: dict) -> str:
    """What a run of the daily mixes did, one line per playlist."""
    mixes = outcome.get("mixes") or {}

    if outcome.get("note") and not mixes:
        return outcome["note"]

    lines = []

    for mix in mixes.values():
        line = f"**{discord.utils.escape_markdown(mix['name'])}**: {mix['tracks']} tracks, {mix['note']}"

        if mix.get("artists"):
            line += " (" + ", ".join(discord.utils.escape_markdown(a) for a in mix["artists"]) + ")"

        if mix.get("missing"):
            line += "\n  not in your library: " + ", ".join(discord.utils.escape_markdown(a) for a in mix["missing"])

        lines.append(line)

    for pick in outcome.get("downloads") or []:
        lines.append(
            f"Downloading **{discord.utils.escape_markdown(pick['artist'])}** — {discord.utils.escape_markdown(pick['album'])}"
        )

    if outcome.get("download_note") and not outcome.get("downloads"):
        lines.append(f"No download: {outcome['download_note']}")

    if outcome.get("note"):
        lines.append(outcome["note"])

    return "\n".join(lines) or "Nothing was done."


class MusicCog(commands.Cog):
    """The /music command group."""

    music = app_commands.Group(name="music", description="Music picked for you from your ListenBrainz listening.")

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _monitor(self) -> DiscoveryMonitor:
        return DiscoveryMonitor(NotificationService(self.bot).routed("torrents"))

    @music.command(name="picks", description="Show the albums picked for you and what is left of this week's limit.")
    @guarded
    async def picks(self, interaction: discord.Interaction):
        monitor = self._monitor()
        state, kept = rotation.state(), rotation.kept()
        text = picks_text(
            monitor.state["picked"],
            time.time(),
            monitor.mode(),
            env.number("MUSIC_DISCOVERY_WEEKLY_ALBUMS", 5, low=0),
            env.number("MUSIC_DISCOVERY_WEEKLY_GB", 10, low=0) * GIB,
            due=lambda pick: due_text(pick, state, kept),
        )

        if len(text) > 2000:
            text = text[:1990].rsplit("\n", 1)[0] + "\n…"

        await interaction.response.send_message(text, ephemeral=True)

    @music.command(name="keep", description="Keep a downloaded album for good, or undo that (administrators).")
    @app_commands.describe(album="An album the bot downloaded", undo="Let the album leave again when its time is over")
    @guarded
    async def keep(self, interaction: discord.Interaction, album: str, undo: bool = False):
        if not is_admin(interaction.user):
            await interaction.response.send_message("Only administrators can do that.", ephemeral=True)
            return

        pick = next((p for p in rotation.present() if p["hash"] == album), None)

        if pick is None:
            await interaction.response.send_message("Choose an album from the list; only albums the bot downloaded are in it.", ephemeral=True)
            return

        if undo:
            rotation.unkeep(album)
        else:
            rotation.keep(pick, time.time())

        name = f"**{discord.utils.escape_markdown(pick['artist'])}** — {discord.utils.escape_markdown(pick['album'])}"
        text = f"{name} is no longer kept by hand." if undo else f"{name} is kept."

        if not rotation.days():
            text += " Nothing is deleted while the rotation is off (MUSIC_ROTATE_DAYS)."

        await interaction.response.send_message(text, ephemeral=True)

    @keep.autocomplete("album")
    async def keep_choices(self, interaction: discord.Interaction, current: str):
        kept, wanted = rotation.kept(), current.casefold()
        names = [(f"{p['artist']} - {p['album']}"[:90] + (" (kept)" if p["hash"] in kept else ""), p["hash"]) for p in reversed(rotation.present())]

        return [app_commands.Choice(name=name, value=value) for name, value in names if wanted in name.casefold()][:25]

    @music.command(name="kept", description="Show the albums and songs you like in Jellyfin, and what you kept.")
    @guarded
    async def kept(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        service = JellyfinService()

        try:
            primary = service.primary_server()
            user_id = await service.find_user_id(primary.name, primary.user) if primary and primary.user else None

            if not user_id:
                raise JellyfinDownloadError("The Jellyfin user (JELLYFIN_1_USER) was not found.")

            text = kept_text(rotation.liked_albums(await service.liked_music(primary.name, user_id)), list(rotation.kept().values()))
        except JellyfinDownloadError as ex:
            text = str(ex)
        finally:
            await service.close()

        await interaction.edit_original_response(content=text)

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
        outcome = await monitor.run(progress_for(interaction))
        picks = outcome["added"] or outcome["would"]

        if not picks:
            await interaction.edit_original_response(content=outcome["note"] or "Nothing was picked.")
            return

        verb = "Added" if outcome["added"] else "Would add (preview, nothing downloaded)"
        lines = [f"{verb} {len(picks)} album{'s' if len(picks) != 1 else ''}; the details are in the alert channel."]
        lines += [f"- {discord.utils.escape_markdown(p['artist'])} — {discord.utils.escape_markdown(p['album'])}" for p in picks]
        await interaction.edit_original_response(content="\n".join(lines))

    @music.command(name="mixes", description="Rebuild the daily mixes in Jellyfin now (administrators).")
    @guarded
    async def mixes(self, interaction: discord.Interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message("Only administrators can do that.", ephemeral=True)
            return

        if not ListenBrainzService().configured:
            await interaction.response.send_message("ListenBrainz is not set up: LISTENBRAINZ_USER and LISTENBRAINZ_TOKEN.", ephemeral=True)
            return

        monitor = PlaylistMonitor(NotificationService(self.bot).routed("torrents"))

        if not monitor.enabled():
            await interaction.response.send_message("The daily mixes are off. MUSIC_PLAYLISTS=true turns them on.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        await interaction.edit_original_response(content=mixes_text(await monitor.run(progress_for(interaction))))


async def setup(bot: commands.Bot):
    await bot.add_cog(MusicCog(bot))
