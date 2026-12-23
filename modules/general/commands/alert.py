"""
/alert test [level]: post a test alert to the alert channel.

Shows that the alert channel, the bot's permissions and the Fluxer
mirror work, and what maintenance mode does to a level. The alert goes
through NotificationService like every real one, so maintenance mode
and quiet hours hold it (except critical). The reply to the command is
private.

/alert history [level] [search]: the alerts of the last 60 days, also
those that were muted, held or already cleared with Seen. Private.
"""

import discord
from discord import app_commands
from discord.ext import commands

from core import maintenance, quiet_hours
from core.notification_service import NotificationService
from modules.general import alert_history
from utils.embeds import create_embed
from utils.open_messages import ExpiringView


LEVELS = [
    app_commands.Choice(name="info", value="info"),
    app_commands.Choice(name="warning", value="warning"),
    app_commands.Choice(name="critical", value="critical"),
    app_commands.Choice(name="recovered", value="recovered"),
    app_commands.Choice(name="success", value="success"),
]


class HistoryView(ExpiringView):
    """The pages of /alert history. The reply is private, so only its owner can press."""

    def __init__(self, interaction: discord.Interaction, found: list[dict], title: str):
        # A private reply can be changed for 15 minutes after the command.
        super().__init__(timeout=5 * 60)

        self.interaction = interaction
        self.found = found
        self.title = title
        self.page = 0
        self._buttons()

    def _buttons(self) -> None:
        self.newer.disabled = self.page <= 0
        self.older.disabled = self.page >= alert_history.pages(self.found) - 1

    def embed(self) -> discord.Embed:
        count = len(self.found)
        embed = create_embed(
            self.interaction,
            title=self.title,
            description=alert_history.describe(self.found, self.page),
        )
        embed.set_footer(
            text=f"{count} alert{'' if count == 1 else 's'} · page {self.page + 1} of {alert_history.pages(self.found)}"
        )
        return embed

    async def _turn(self, interaction: discord.Interaction, step: int) -> None:
        self.page = min(max(self.page + step, 0), alert_history.pages(self.found) - 1)
        self._buttons()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="Newer", style=discord.ButtonStyle.secondary)
    async def newer(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._turn(interaction, -1)

    @discord.ui.button(label="Older", style=discord.ButtonStyle.secondary)
    async def older(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._turn(interaction, 1)

    async def on_timeout(self) -> None:
        try:
            await self.interaction.edit_original_response(view=None)
        except discord.HTTPException:
            pass


class AlertCog(commands.Cog):
    """The /alert command group."""

    # Administrators only by default, changeable under Server Settings
    # > Integrations.
    alert_group = app_commands.Group(
        name="alert",
        description="Alert tools.",
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.notifications = NotificationService(bot)

    @alert_group.command(
        name="test",
        description="Post a test alert to the alert channel.",
    )
    @app_commands.describe(level="The kind of alert to send (default: info).")
    @app_commands.choices(level=LEVELS)
    async def test(
        self,
        interaction: discord.Interaction,
        level: app_commands.Choice[str] | None = None,
    ):
        await interaction.response.defer(ephemeral=True)

        name = level.value if level else "info"
        send = getattr(self.notifications, name)

        await self.notifications.end_maintenance_if_expired()

        message = await send(
            title=f"Test Alert ({name})",
            description=(
                f"<@{interaction.user.id}> sent this with `/alert test`. "
                "Nothing is wrong."
            ),
        )

        if message is not None:
            channel = getattr(message, "channel", None)
            where = f"<#{channel.id}>" if channel is not None else "the alert channel"
            await interaction.followup.send(
                f"The {name} test alert was posted in {where}.",
                ephemeral=True,
            )
            return

        if maintenance.active():
            reason = (
                "Maintenance mode is on and mutes this level. Critical "
                "alerts still come through; see `/maintenance status`."
            )
        elif quiet_hours.active() and name in maintenance.MUTED_LEVELS:
            reason = (
                "Quiet hours are on and hold this level; it is posted in the "
                "summary when they end. Critical alerts still come through."
            )
        else:
            reason = (
                "The alert channel was not found. Check `ALERT_CHANNEL_ID` "
                "and that the bot can see and write in that channel."
            )

        await interaction.followup.send(
            f"The {name} test alert was not posted. {reason}",
            ephemeral=True,
        )

    @alert_group.command(
        name="history",
        description="The alerts of the last 60 days, newest first.",
    )
    @app_commands.describe(
        level="Only alerts of this kind.",
        search="Only alerts with this text in their title or message.",
    )
    @app_commands.choices(level=LEVELS)
    async def history(
        self,
        interaction: discord.Interaction,
        level: app_commands.Choice[str] | None = None,
        search: str = "",
    ):
        found = alert_history.entries(level.value if level else "", search)
        title = "Alert History" + (f" · {level.value}" if level else "") + (f" · {search.strip()[:80]}" if search.strip() else "")
        view = HistoryView(interaction, found, title)

        if alert_history.pages(found) == 1:
            view.stop()
            await interaction.response.send_message(embed=view.embed(), ephemeral=True)
            return

        await interaction.response.send_message(embed=view.embed(), view=view, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(AlertCog(bot))
