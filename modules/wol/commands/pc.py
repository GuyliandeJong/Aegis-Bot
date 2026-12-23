"""
/pc shutdown: turn the configured computer off through GPTWOL.

GPTWOL sends a Sleep-on-LAN packet; the Sleep-on-LAN program on the
computer runs the shutdown command (see docs/features.md). Nothing
answers that packet, so the command watches the computer afterwards and
reports whether it really turned off.
"""

import asyncio
import time

import discord
from discord import app_commands
from discord.ext import commands

from config.settings import settings
from core import activity_log
from modules.wol import cleanup
from modules.wol.gptwol_service import GPTWOLService
from utils import theme
from utils.logger import logger
from utils.open_messages import ExpiringView


CONFIRM_SECONDS = 60

# How often, and for how long, the computer is checked after the request.
CHECK_SECONDS = 10
WATCH_SECONDS = 240
# One missed answer is not "off".
OFF_READINGS = 2


def _embed(title: str, message: str, color=theme.PRIMARY_COLOR) -> discord.Embed:
    return discord.Embed(
        title=title,
        description=f"**Computer**\n{settings.GPTWOL_TARGET_NAME}\n\n{message}",
        color=color,
        timestamp=discord.utils.utcnow(),
    )


async def _status(service: GPTWOLService) -> str:
    return await service.check_status(
        ip_address=settings.GPTWOL_TARGET_IP,
        test_type=settings.GPTWOL_TARGET_TEST_TYPE,
    )


async def shut_down(service: GPTWOLService, show) -> discord.Embed:
    """
    Send the request and watch the computer. show(embed) displays the
    progress; the returned embed is the outcome.
    """
    # GPTWOL's request is a toggle: sent to a computer that is off, it
    # would wake it. So the state is read again right before sending.
    try:
        if await _status(service) != "awake":
            return _embed("Computer Already Off", "The computer is already off.")

        await service.send_wol_or_sol(mac_address=settings.GPTWOL_TARGET_MAC)
    except Exception as ex:
        logger.exception("[WOL] Shutdown through GPTWOL failed: %s", ex)
        return _embed(
            "Shutdown Failed",
            "GPTWOL could not be reached or refused the request. Check the bot log.",
            theme.ERROR_COLOR,
        )

    await show(
        _embed(
            "Shutdown Sent",
            "Waiting for the computer to turn off. To stop it, run "
            "`shutdown /a` on the computer.",
        )
    )

    deadline = time.monotonic() + WATCH_SECONDS
    off = 0

    while time.monotonic() < deadline:
        await asyncio.sleep(CHECK_SECONDS)

        try:
            off = off + 1 if await _status(service) == "asleep" else 0
        except Exception as ex:
            logger.debug("[WOL] Status check during a shutdown failed: %s", ex)
            off = 0

        if off >= OFF_READINGS:
            return _embed("Computer Off", "The computer has shut down.", theme.SUCCESS_COLOR)

    return _embed(
        "Computer Still On",
        "The request was sent, but the computer is still on. The shutdown "
        "was stopped on the computer, or Sleep-on-LAN is not running there "
        "or is blocked by its firewall.",
        theme.WARNING_COLOR,
    )


class ShutdownView(ExpiringView):
    """Shut down and Cancel, for the person who ran the command."""

    def __init__(self, user_id: int, service: GPTWOLService):
        super().__init__(timeout=CONFIRM_SECONDS)
        self.user_id = user_id
        self.service = service

        confirm = discord.ui.Button(label="Shut down", style=discord.ButtonStyle.danger)
        confirm.callback = self._confirm
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)
        cancel.callback = self._cancel
        self.add_item(confirm)
        self.add_item(cancel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user_id:
            return True

        await interaction.response.send_message(
            "Only the person who started this can use these controls.",
            ephemeral=True,
        )
        return False

    async def _cancel(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.defer()
        await cleanup.delete(self.message)

    async def on_timeout(self) -> None:
        await cleanup.delete(self.message)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        self.stop()
        await interaction.response.defer()

        activity_log.record("pc_shutdown", user=interaction.user.id)
        logger.info(
            "[WOL] Shutdown of %s requested by %s.",
            settings.GPTWOL_TARGET_NAME,
            interaction.user,
        )

        async def show(embed: discord.Embed) -> None:
            try:
                await interaction.edit_original_response(embed=embed, view=None)
            except discord.HTTPException as ex:
                logger.warning("[WOL] Could not update the shutdown message: %s", ex)

        outcome = await shut_down(self.service, show)
        logger.info("[WOL] Shutdown of %s: %s.", settings.GPTWOL_TARGET_NAME, outcome.title)
        await show(outcome)
        cleanup.remove_later(self.message)


class PC(commands.Cog):
    """The /pc command group."""

    # Administrators only by default, like /wol. This can be changed per
    # user or role in Discord under Server Settings > Integrations.
    pc = app_commands.Group(
        name="pc",
        description="Control the configured computer.",
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot):
        self.bot = bot
        self.service = GPTWOLService()

    @pc.command(
        name="shutdown",
        description="Shut the configured computer down. Open programs are closed without saving.",
    )
    async def shutdown(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            status = await _status(self.service)
        except Exception as ex:
            logger.exception("[WOL] Failed to check computer status before shutdown: %s", ex)
            cleanup.remove_later(
                await interaction.followup.send(
                    "Unable to determine the computer's current status.", wait=True
                )
            )
            return

        if status != "awake":
            cleanup.remove_later(
                await interaction.followup.send(
                    embed=_embed("Computer Already Off", "The computer is already off."),
                    wait=True,
                )
            )
            return

        view = ShutdownView(interaction.user.id, self.service)
        view.message = await interaction.followup.send(
            embed=_embed(
                "Shut Down Computer?",
                "Open programs are closed without saving.",
                theme.WARNING_COLOR,
            ),
            view=view,
            wait=True,
        )


async def setup(bot):
    await bot.add_cog(PC(bot))
