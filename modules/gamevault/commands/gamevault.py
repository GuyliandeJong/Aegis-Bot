"""
/gamevault: look at your GameVault game library.

    /gamevault status         is the server up, its version, how many games
    /gamevault search <text>  games whose title matches
    /gamevault recent         the games added last
    /gamevault reindex        make the server read its games folder again
                              (administrators)
    /gamevault track <game>   follow a game's updates, whatever its play state
    /gamevault untrack <game> stop following it (always wins)
    /gamevault tracking       which games are followed, and why
    /gamevault updates [game] look for newer releases now

Reads use the GameVault user behind GAMEVAULT_API_KEY; the replies are
private. Re-indexing needs that user to be an administrator in
GameVault, and the Discord user to be one here. The track, untrack and
updates commands are for administrators too (see tracking.py and
update_monitor.py for what "followed" means).
"""

import discord
from discord import app_commands
from discord.ext import commands

import time

from modules.gamevault import tracking, update_engine, update_monitor
from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
from modules.gamevault.update_view import UpdatesView, describe
from modules.torrents import pc_library
from utils import theme
from utils.embed_models import EmbedField
from utils.embeds import create_embed
from utils.formatting import format_bytes
from utils.logger import logger


GAME_EMOJI = "🎮"
SHOWN = 10

# More followed games than this are not checked in one reply: Discord
# gives 15 minutes, and a game takes five to twenty seconds.
MAX_NOW = 40


def _is_admin(user) -> bool:
    permissions = getattr(user, "guild_permissions", None)
    return bool(permissions and permissions.administrator)


def game_line(game: dict, with_added: bool = False) -> str:
    """One game: title, version, size and optionally when it was added."""
    line = f"**{discord.utils.escape_markdown(game['title'])}**"

    if game["version"]:
        line += f" ({discord.utils.escape_markdown(game['version'])})"

    if game["early_access"]:
        line += " · early access"

    if game["size"]:
        line += f" — {format_bytes(game['size'])}"

    if with_added and game["added"] is not None:
        line += f" · added <t:{int(game['added'].timestamp())}:R>"

    return line


class GameVaultCog(commands.Cog):
    """The /gamevault command group."""

    gamevault = app_commands.Group(
        name="gamevault",
        description="Your GameVault game library.",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def _begin(self, interaction: discord.Interaction):
        """Defer and return the service, or answer that it is not set up."""
        service = GameVaultService()

        if not service.configured:
            await interaction.response.send_message(
                "GameVault is not set up: GAMEVAULT_URL and GAMEVAULT_API_KEY.",
                ephemeral=True,
            )
            return None

        await interaction.response.defer(ephemeral=True)
        return service

    @gamevault.command(
        name="status",
        description="Is GameVault up, which version, and how many games.",
    )
    async def status(self, interaction: discord.Interaction):
        service = await self._begin(interaction)

        if service is None:
            return

        try:
            status = await service.status()
        except GameVaultError as ex:
            await interaction.followup.send(
                embed=create_embed(
                    interaction=interaction,
                    title=f"{theme.ERROR_EMOJI} GameVault",
                    description=str(ex),
                    color=theme.ERROR_COLOR,
                ),
                ephemeral=True,
            )
            return

        healthy = status.get("status") == "HEALTHY"
        fields = [
            EmbedField(
                "Status",
                f"{theme.SUCCESS_EMOJI if healthy else theme.ERROR_EMOJI} "
                f"{status.get('status', 'unknown').capitalize()}",
                inline=True,
            ),
            EmbedField("Version", f"`{status.get('version') or 'unknown'}`", inline=True),
        ]

        try:
            fields.append(EmbedField("Games", f"{await service.count():,}", inline=True))
        except GameVaultError as ex:
            fields.append(EmbedField("Games", str(ex), inline=False))

        await interaction.followup.send(
            embed=create_embed(
                interaction=interaction,
                title=f"{GAME_EMOJI} GameVault",
                color=theme.SUCCESS_COLOR if healthy else theme.ERROR_COLOR,
                fields=fields,
            ),
            ephemeral=True,
        )

    @gamevault.command(
        name="search",
        description="Find games in your GameVault library by title.",
    )
    @app_commands.describe(text="Part of the title.")
    async def search(self, interaction: discord.Interaction, text: str):
        service = await self._begin(interaction)

        if service is None:
            return

        try:
            games, total = await service.search(text.strip(), SHOWN)
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        if not games:
            await interaction.followup.send(
                f"No game in GameVault matches `{discord.utils.escape_markdown(text.strip())[:80]}`.",
                ephemeral=True,
            )
            return

        more = f"\n…and {total - len(games)} more." if total > len(games) else ""
        await interaction.followup.send(
            embed=create_embed(
                interaction=interaction,
                title=f"{GAME_EMOJI} GameVault: {total} match{'es' if total != 1 else ''}",
                description="\n".join(game_line(game, True) for game in games) + more,
                color=theme.INFO_COLOR,
            ),
            ephemeral=True,
        )

    @gamevault.command(
        name="recent",
        description="The games added to GameVault last.",
    )
    async def recent(self, interaction: discord.Interaction):
        service = await self._begin(interaction)

        if service is None:
            return

        try:
            games = await service.recent(SHOWN)
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        await interaction.followup.send(
            embed=create_embed(
                interaction=interaction,
                title=f"{GAME_EMOJI} Recently added to GameVault",
                description="\n".join(game_line(game, True) for game in games)
                or "The library is empty.",
                color=theme.INFO_COLOR,
            ),
            ephemeral=True,
        )

    @gamevault.command(
        name="reindex",
        description="Make GameVault read its games folder again.",
    )
    async def reindex(self, interaction: discord.Interaction):
        if not _is_admin(interaction.user):
            await interaction.response.send_message(
                "Only administrators can re-index the library.",
                ephemeral=True,
            )
            return

        service = await self._begin(interaction)

        if service is None:
            return

        try:
            before, after = await service.reindex()
        except GameVaultError as ex:
            logger.warning("[GameVault] Re-index failed: %s", ex)
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        logger.info(
            "[GameVault] %s re-indexed the library (%s to %s games).",
            interaction.user,
            before,
            after,
        )
        change = after - before
        what = (
            f"{change:+,} game{'s' if abs(change) != 1 else ''} since before"
            if change
            else "no change in the number of games"
        )
        await interaction.followup.send(
            f"{theme.SUCCESS_EMOJI} GameVault read its games folder again. "
            f"It holds {after:,} game{'s' if after != 1 else ''} now ({what}).",
            ephemeral=True,
        )

    # ------------------------------------------------------------
    # Following games and looking for updates
    # ------------------------------------------------------------

    _titles = (0.0, {})

    async def _library(self) -> dict:
        """The library by game, kept for a minute (autocomplete asks often)."""
        stamp, entries = self._titles

        if entries and time.time() - stamp < 60:
            return entries

        entries = update_engine.group_library(await GameVaultService().library())
        self._titles = (time.time(), entries)

        return entries

    async def _titles_for(self, interaction: discord.Interaction, current: str):
        if not _is_admin(interaction.user) or not GameVaultService().configured:
            return []

        try:
            entries = await self._library()
        except GameVaultError:
            return []

        wanted = current.strip().lower()

        return [
            app_commands.Choice(name=entry["title"][:100], value=entry["title"][:100])
            for entry in sorted(entries.values(), key=lambda e: e["title"].lower())
            if wanted in entry["title"].lower()
        ][:25]

    @staticmethod
    def _find(entries: dict, text: str) -> str | None:
        """The key of the game called `text`, exactly or by its words."""
        key = pc_library.normalise(text)

        if key in entries:
            return key

        words = key.split()
        found = [k for k in entries if all(word in k.split() for word in words)]

        return found[0] if len(found) == 1 else None

    async def _admin_only(self, interaction: discord.Interaction) -> bool:
        """True when it may go on; otherwise answers and returns False."""
        if not _is_admin(interaction.user):
            await interaction.response.send_message(
                "Only administrators can do that.", ephemeral=True
            )
            return False

        if not GameVaultService().configured:
            await interaction.response.send_message(
                "GameVault is not set up: GAMEVAULT_URL and GAMEVAULT_API_KEY.",
                ephemeral=True,
            )
            return False

        return True

    async def _set_mode(self, interaction: discord.Interaction, game: str, mode: str, said: str):
        if not await self._admin_only(interaction):
            return

        await interaction.response.defer(ephemeral=True)

        try:
            entries = await self._library()
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        key = self._find(entries, game)

        if key is None:
            await interaction.followup.send(
                f"No single game in GameVault matches `{discord.utils.escape_markdown(game)[:80]}`.",
                ephemeral=True,
            )
            return

        state = tracking.load()
        tracking.set_mode(state, key, mode)
        tracking.save(state)
        await interaction.followup.send(
            f"{theme.SUCCESS_EMOJI} {said} **{discord.utils.escape_markdown(entries[key]['title'])}**.",
            ephemeral=True,
        )

    @gamevault.command(
        name="track",
        description="Follow a game's updates, whatever its play state.",
    )
    @app_commands.describe(game="The game, as listed in GameVault.")
    async def track(self, interaction: discord.Interaction, game: str):
        await self._set_mode(interaction, game, "pinned", "Following")

    @gamevault.command(
        name="untrack",
        description="Stop following a game's updates, even if you are playing it.",
    )
    @app_commands.describe(game="The game, as listed in GameVault.")
    async def untrack(self, interaction: discord.Interaction, game: str):
        await self._set_mode(interaction, game, "ignored", "No longer following")

    @track.autocomplete("game")
    async def track_titles(self, interaction: discord.Interaction, current: str):
        return await self._titles_for(interaction, current)

    @untrack.autocomplete("game")
    async def untrack_titles(self, interaction: discord.Interaction, current: str):
        return await self._titles_for(interaction, current)

    @gamevault.command(
        name="tracking",
        description="Which games are followed for updates, and why.",
    )
    async def tracking_list(self, interaction: discord.Interaction):
        if not await self._admin_only(interaction):
            return

        await interaction.response.defer(ephemeral=True)

        try:
            entries, tracked, state = await update_monitor.load_tracked()
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        user = tracking.track_user()
        by_reason: dict[str, list[str]] = {}

        for key, why in tracked.items():
            by_reason.setdefault(why, []).append(entries[key]["title"])

        lines = []

        for why, titles in sorted(by_reason.items()):
            names = ", ".join(sorted(titles, key=str.lower))
            lines.append(f"**{why.capitalize()}** ({len(titles)}): {names}"[:900])

        muted = [entries[k]["title"] for k, m in state["modes"].items() if m == "ignored" and k in entries]

        if muted:
            lines.append(f"**Muted** ({len(muted)}): " + ", ".join(sorted(muted, key=str.lower))[:800])

        header = (
            f"Play states of GameVault user `{user}` count: "
            + ", ".join(sorted(tracking.track_states())).lower().replace("_", " ")
            if user
            else "GAMEVAULT_TRACK_USER is not set, so only pinned games are followed."
        )
        last = state["last_run"]
        footer = (
            f"Last weekly check: <t:{int(last)}:R>."
            if last
            else "The weekly check has not run yet."
        )
        enabled = "on" if update_monitor.UpdateMonitor.enabled() else "off (GAMEVAULT_UPDATE_CHECKS)"
        await interaction.followup.send(
            embed=create_embed(
                interaction=interaction,
                title=f"{GAME_EMOJI} Games followed for updates: {len(tracked)}",
                description="\n\n".join([header] + (lines or ["No game is followed."]) + [f"{footer} Weekly check: {enabled}."])[:4000],
                color=theme.INFO_COLOR,
            ),
            ephemeral=True,
        )

    @gamevault.command(
        name="updates",
        description="Look for newer releases of one game, or of all followed games, now.",
    )
    @app_commands.describe(game="One game; leave empty for every followed game (takes minutes).")
    async def updates(self, interaction: discord.Interaction, game: str | None = None):
        if not await self._admin_only(interaction):
            return

        if not update_monitor.jackett_configured():
            await interaction.response.send_message(
                "Update checks need JACKETT_URL and JACKETT_API_KEY.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        keys = None

        if not game:
            try:
                _entries, tracked, _state = await update_monitor.load_tracked()
            except GameVaultError as ex:
                await interaction.followup.send(str(ex), ephemeral=True)
                return

            if len(tracked) > MAX_NOW:
                await interaction.followup.send(
                    f"{len(tracked)} games are followed, too many to check in one reply "
                    f"(about {len(tracked) * 10 // 60} minutes; Discord allows 15). "
                    "Name one game, or let the weekly check do them in the background.",
                    ephemeral=True,
                )
                return

            keys = list(tracked)

        if game:
            try:
                key = self._find(await self._library(), game)
            except GameVaultError as ex:
                await interaction.followup.send(str(ex), ephemeral=True)
                return

            if key is None:
                await interaction.followup.send(
                    f"No single game in GameVault matches `{discord.utils.escape_markdown(game)[:80]}`.",
                    ephemeral=True,
                )
                return

            keys = [key]

        try:
            checks, _entries, _torrents, _tracked = await update_monitor.collect(keys)
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        found = [check for check in checks if check.candidates]
        blocks = [describe(check) for check in found[:10]]

        if game and checks:
            # One game: always say what was looked at, even when nothing is newer.
            one = checks[0]
            blocks.append(
                f"Searched `{one.searched}`: {one.matched} matching release(s)"
                + (f", search failed ({one.error})" if one.error else "")
                + f". You have: {one.have.describe()} (from {one.source})."
            )
        elif not found:
            blocks.append(f"Checked {len(checks)} game(s): no newer release found.")
        else:
            blocks.append(f"Checked {len(checks)} game(s); {len(found)} with something newer.")

        view = UpdatesView(self.bot, found) if found else None
        await interaction.followup.send(
            embed=create_embed(
                interaction=interaction,
                title=f"{GAME_EMOJI} Game updates",
                description="\n\n".join(blocks)[:4000],
                color=theme.INFO_COLOR,
            ),
            view=view,
            ephemeral=True,
        )

        if view is not None:
            view.message = await interaction.original_response()

    @updates.autocomplete("game")
    async def updates_titles(self, interaction: discord.Interaction, current: str):
        return await self._titles_for(interaction, current)


async def setup(bot: commands.Bot):
    await bot.add_cog(GameVaultCog(bot))
