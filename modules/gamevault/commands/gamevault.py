"""
/gamevault: look at your GameVault game library.

    /gamevault status         is the server up, its version, how many games
    /gamevault search <text>  games whose title matches
    /gamevault recent         the games added last
    /gamevault reindex        make the server read its games folder again
                              (administrators)

Reads use the GameVault user behind GAMEVAULT_API_KEY; the replies are
private. Re-indexing needs that user to be an administrator in
GameVault, and the Discord user to be one here.
"""

import discord
from discord import app_commands
from discord.ext import commands

from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
from utils import theme
from utils.embed_models import EmbedField
from utils.embeds import create_embed
from utils.formatting import format_bytes
from utils.logger import logger


GAME_EMOJI = "🎮"
SHOWN = 10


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


async def setup(bot: commands.Bot):
    await bot.add_cog(GameVaultCog(bot))
