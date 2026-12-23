"""
/alert test [level]: post a test alert to the alert channel.

Shows that the alert channel, the bot's permissions and the Fluxer
mirror work, and what maintenance mode does to a level. The alert goes
through NotificationService like every real one, so maintenance mode
and quiet hours hold it (except critical). The reply to the command is
private.

/alert history [show] [search]: the alerts of the last 60 days, also
those that were muted, held or already cleared with Seen. Private.
"""

from datetime import datetime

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


SHOW = [app_commands.Choice(name=name, value=value) for value, name in alert_history.FILTERS.items()]


class HistoryView(ExpiringView):
    """The list of /alert history, and one alert opened from it. The reply is private, so only its owner can press."""

    def __init__(self, interaction: discord.Interaction, show: str, search: str):
        super().__init__(timeout=10 * 60)

        self.interaction = interaction
        self.search = search.strip()
        self.opened: dict | None = None
        self._show(show)

    def _show(self, show: str) -> None:
        self.show = show
        self.found = alert_history.rows(show, self.search)
        self.page = 0
        self._build()

    def _button(self, label: str, action, disabled: bool = False) -> None:
        button = discord.ui.Button(label=label, disabled=disabled, row=2)
        button.callback = action
        self.add_item(button)

    def _build(self) -> None:
        """The menus and buttons that belong to what is shown now."""
        self.clear_items()

        if self.opened is not None:
            self._button("Back to the list", self._back)
            return

        self.filter = discord.ui.Select(
            row=0,
            options=[
                discord.SelectOption(label=name, value=value, default=value == self.show)
                for value, name in alert_history.FILTERS.items()
            ],
        )
        self.filter.callback = self._filtered
        self.add_item(self.filter)

        shown = alert_history.on_page(self.found, self.page)

        if shown:
            self.picker = discord.ui.Select(
                row=1,
                placeholder="Open an alert to read it…",
                options=[
                    discord.SelectOption(
                        label=row["title"][:100],
                        value=str(index),
                        emoji=alert_history.MARKS.get(row["level"], "🔵"),
                        description=" · ".join(filter(None, [
                            datetime.fromtimestamp(row["start"]).strftime("%d %b %H:%M"),
                            f"{row['times']} times" if row["times"] > 1 else "",
                            alert_history.status(row),
                        ]))[:100],
                    )
                    for index, row in enumerate(shown)
                ],
            )
            self.picker.callback = self._picked
            self.add_item(self.picker)

        last = alert_history.pages(self.found) - 1

        if last:
            self._button("Newer", self._newer, self.page <= 0)
            self._button("Older", self._older, self.page >= last)

    def embed(self) -> discord.Embed:
        if self.opened is not None:
            status = alert_history.status(self.opened)
            embed = create_embed(
                self.interaction,
                title=self.opened["title"][:200] + (f" · {status}" if status else ""),
                description=alert_history.detail(self.opened),
            )
            embed.remove_footer()
        else:
            count = len(self.found)
            embed = create_embed(
                self.interaction,
                title=f"Alert History · {alert_history.FILTERS[self.show]}"
                + (f" · “{self.search[:80]}”" if self.search else ""),
                description=alert_history.describe(self.found, self.page),
            )
            embed.set_footer(
                text=f"{count} in the last 60 days · page {self.page + 1} of {alert_history.pages(self.found)}"
            )

        embed.timestamp = None

        return embed

    async def _update(self, interaction: discord.Interaction) -> None:
        # The newest press can change the reply the longest.
        self.interaction = interaction
        self._build()
        await interaction.response.edit_message(embed=self.embed(), view=self)

    async def _filtered(self, interaction: discord.Interaction) -> None:
        self._show(self.filter.values[0])
        await self._update(interaction)

    async def _picked(self, interaction: discord.Interaction) -> None:
        self.opened = alert_history.on_page(self.found, self.page)[int(self.picker.values[0])]
        await self._update(interaction)

    async def _back(self, interaction: discord.Interaction) -> None:
        self.opened = None
        await self._update(interaction)

    async def _newer(self, interaction: discord.Interaction) -> None:
        self.page = max(self.page - 1, 0)
        await self._update(interaction)

    async def _older(self, interaction: discord.Interaction) -> None:
        self.page = min(self.page + 1, alert_history.pages(self.found) - 1)
        await self._update(interaction)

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
        description="The problems and other alerts of the last 60 days.",
    )
    @app_commands.describe(
        show="What to list (default: problems, or everything when searching).",
        search="Only alerts with this text in their title or message.",
    )
    @app_commands.choices(show=SHOW)
    async def history(
        self,
        interaction: discord.Interaction,
        show: app_commands.Choice[str] | None = None,
        search: str = "",
    ):
        chosen = show.value if show else "all" if search.strip() else "problems"
        view = HistoryView(interaction, chosen, search)
        await interaction.response.send_message(embed=view.embed(), view=view, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(AlertCog(bot))
