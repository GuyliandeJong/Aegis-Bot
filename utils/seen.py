"""
The "Seen" button under every message in the alert channel: an alert stays
until an administrator presses it, then the message is removed.

One persistent view answers the button of every message, so it also works
after a restart and once the message's own buttons have expired. It is a
plain button with a fixed id: discord.py drops a DynamicItem for all
messages as soon as one view that holds it ends.
"""

import discord

from core import open_alerts
from utils.logger import logger
from utils.permissions import is_admin


CUSTOM_ID = "aegis:seen"


async def _remove(message) -> None:
    try:
        await message.delete()
    except discord.NotFound:
        pass


class SeenButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Seen", style=discord.ButtonStyle.secondary, custom_id=CUSTOM_ID)

    async def callback(self, interaction: discord.Interaction):
        if not is_admin(interaction.user):
            await interaction.response.send_message("Only administrators can clear alerts.", ephemeral=True)
            return

        await interaction.response.defer()
        message = interaction.message

        try:
            await _remove(message)

            for message_id in open_alerts.seen(message.id):
                await _remove(message.channel.get_partial_message(message_id))
        except discord.HTTPException as ex:
            logger.warning("[Seen] Could not remove an alert: %s", ex)
            await interaction.followup.send("The alert could not be removed. Try again.", ephemeral=True)


class SeenView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(SeenButton())


def listen(bot) -> None:
    """Answer the button of every message. Called once, before the bot starts."""
    bot.add_view(SeenView())


def in_alert_channel(channel_id) -> bool:
    # Imported here: views are also used by scripts without settings.
    from config.settings import settings

    return channel_id is not None and channel_id == getattr(settings, "ALERT_CHANNEL_ID", None)


def only(channel_id) -> discord.ui.View | None:
    """
    What is left under a message in this channel without buttons of its
    own: Seen in the alert channel, nothing elsewhere.
    """
    if not in_alert_channel(channel_id):
        return None

    view = SeenView()

    # A stopped view is sent but not kept in memory per message; the one
    # from listen() answers the button.
    view.stop()

    return view


def leftover(message) -> discord.ui.View | None:
    """only() for the channel a message is in."""
    return only(getattr(getattr(message, "channel", None), "id", None))


def add_to(view: discord.ui.View | None, channel) -> discord.ui.View | None:
    """The view to post in `channel`, with Seen in the alert channel."""
    channel_id = getattr(channel, "id", None)

    if view is None:
        return only(channel_id)

    if in_alert_channel(channel_id):
        view.add_item(SeenButton())

    return view


def pressed(interaction: discord.Interaction) -> bool:
    """Whether this is a press on Seen, for views with a check of their own."""
    return (getattr(interaction, "data", None) or {}).get("custom_id") == CUSTOM_ID
