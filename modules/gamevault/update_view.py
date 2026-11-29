"""The announcement of newer game releases, with what to do about them."""

import discord

from modules.gamevault import tracking, update_engine
from utils.formatting import format_bytes
from utils.logger import logger
from utils.open_messages import ExpiringView


MAX_LISTED = 10


def _is_admin(user) -> bool:
    permissions = getattr(user, "guild_permissions", None)
    return bool(permissions and permissions.administrator)


def describe(check, auto: str = "") -> str:
    """Three short lines for one game: what you have, the best release, extras."""
    best = check.candidates[0]
    result = best.result
    title = discord.utils.escape_markdown(check.title)
    baseline = f"<t:{int(check.baseline.timestamp())}:D>" if check.baseline else "unknown date"
    sure = "newer version" if best.confidence == "update" else "possibly newer"
    details = [best.label(), format_bytes(result.get("size", 0))]

    if result.get("uploader"):
        details.append(f"by {result['uploader']}")

    details.append(f"{int(result.get('seeders') or 0)} seeders")
    lines = [
        f"**{title}** · {sure}",
        f"You have: {check.have.describe()} (from {check.source}, {baseline})",
        f"Release: `{str(result.get('title', ''))[:120]}` · " + " · ".join(details),
    ]

    if len(check.candidates) > 1:
        lines.append(f"{len(check.candidates) - 1} more candidate(s)")

    if auto:
        lines.append(auto)

    return "\n".join(lines)


class UpdatesView(ExpiringView):
    """Show the releases of a game, or stop tracking it."""

    def __init__(self, bot, checks: list):
        # Long enough to see it the next morning.
        super().__init__(timeout=24 * 60 * 60)

        self.bot = bot
        self.message = None
        # The option values are positions: a game's key can be longer
        # than the 100 characters Discord allows in a value.
        self.games = {str(i): check for i, check in enumerate(checks[:25])}
        options = [
            discord.SelectOption(label=check.title[:100] or "Game", value=position)
            for position, check in self.games.items()
        ]

        show = discord.ui.Select(placeholder="Show the releases of...", options=options)
        show.callback = self._show
        self.add_item(show)

        mute = discord.ui.Select(placeholder="Stop tracking...", options=options)
        mute.callback = self._mute
        self.add_item(mute)

    async def _show(self, interaction: discord.Interaction):
        check = self.games[interaction.data["values"][0]]
        cog = self.bot.get_cog("Torrent")

        if cog is None:
            await interaction.response.send_message(
                "The torrent commands are not loaded.", ephemeral=True
            )
            return

        # The normal PC search, with its buttons and approvals.
        await cog._search(interaction, query=check.searched, category="PC")

    async def _mute(self, interaction: discord.Interaction):
        if not _is_admin(interaction.user):
            await interaction.response.send_message(
                "Only administrators can change what is tracked.", ephemeral=True
            )
            return

        check = self.games[interaction.data["values"][0]]
        state = tracking.load()
        tracking.set_mode(state, check.key, "ignored")
        tracking.save(state)
        logger.info("[GameVault] %s stopped tracking %s.", interaction.user, check.title)
        await interaction.response.send_message(
            f"Stopped tracking **{discord.utils.escape_markdown(check.title)}**. "
            "`/gamevault track` brings it back.",
            ephemeral=True,
        )
