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


def have_note(check) -> str:
    """What you have in GameVault, for the top of the search results."""
    when = (
        f"<t:{int(check.baseline.timestamp())}:D>" if check.baseline else "unknown date"
    )
    files = ", ".join(f"`{name[:80]}`" for name in check.files[:2])
    more = f" and {len(check.files) - 2} more" if len(check.files) > 2 else ""

    return (
        f"📦 **You have in GameVault:** {check.have.describe()}"
        + (f" · {files}{more}" if files else "")
        + f" · from {check.source}, {when}"
    )


class UpdatesView(ExpiringView):
    """
    Buttons under an update announcement: show the releases of a game
    (the normal PC search) or stop following it. One game gets two
    buttons; several games get a pair each, named after the game.
    """

    def __init__(self, bot, checks: list):
        # Long enough to see it the next morning.
        super().__init__(timeout=24 * 60 * 60)

        self.bot = bot
        self.message = None
        self.games = {str(i): check for i, check in enumerate(checks[:MAX_LISTED])}
        single = len(self.games) == 1

        for position, check in self.games.items():
            name = check.title[:28]
            show = discord.ui.Button(
                label="Show the releases" if single else f"Releases: {name}"[:80],
                style=discord.ButtonStyle.success,
            )
            show.callback = self._callback(self._show, position)
            self.add_item(show)

            mute = discord.ui.Button(
                label="Stop tracking" if single else f"Stop: {name}"[:80],
                style=discord.ButtonStyle.secondary,
            )
            mute.callback = self._callback(self._mute, position)
            self.add_item(mute)

    @staticmethod
    def _callback(handler, position: str):
        async def call(interaction: discord.Interaction):
            await handler(interaction, position)

        return call

    async def _show(self, interaction: discord.Interaction, position: str):
        check = self.games[position]
        cog = self.bot.get_cog("Torrent")

        if cog is None:
            await interaction.response.send_message(
                "The torrent commands are not loaded.", ephemeral=True
            )
            return

        # The normal PC search, with its buttons and approvals, with what
        # you have on top. The game is in your library, so the "you
        # already have it" check of the games folder is skipped.
        await cog._search(
            interaction,
            query=check.searched,
            category="PC",
            skip_jellyfin=True,
            note=have_note(check),
        )

    async def _mute(self, interaction: discord.Interaction, position: str):
        if not _is_admin(interaction.user):
            await interaction.response.send_message(
                "Only administrators can change what is tracked.", ephemeral=True
            )
            return

        check = self.games[position]
        state = tracking.load()
        tracking.set_mode(state, check.key, "ignored")
        tracking.save(state)
        logger.info("[GameVault] %s stopped tracking %s.", interaction.user, check.title)
        await interaction.response.send_message(
            f"Stopped tracking **{discord.utils.escape_markdown(check.title)}**. "
            "`/gamevault track` brings it back.",
            ephemeral=True,
        )
