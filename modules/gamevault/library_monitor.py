"""Tells when games were added to the GameVault library."""

import json
import os

from config.paths import DATA_DIR
from core.base_monitor import BaseMonitor
from modules.gamevault import tracking
from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
from modules.torrents import pc_library
from utils.formatting import format_bytes
from utils.logger import logger
from discord.utils import escape_markdown


class LibraryMonitor(BaseMonitor):
    """
    Posts "New Games in GameVault" when games appear in the library.

    Every GAMEVAULT_INTERVAL seconds (default 600) it reads the newest
    100 games and compares their creation time with the newest one it
    has seen. The first check only remembers where the library stands,
    so an existing library gives no alert. A server that does not answer
    is skipped without an alert and tried again next time.

    GAMEVAULT_NEW_GAMES_ALERT=false turns the alert off.
    """

    STATE_FILE = DATA_DIR / "gamevault_library_state.json"

    INTERVAL = 600
    TIMEOUT = 60

    # Games listed in one message; the rest is counted.
    LISTED = 10

    # The newest games read per check. More than this added between two
    # checks are still counted, but only this many can be listed.
    READ = 100

    def __init__(self, notification_service):
        self.notification_service = notification_service
        self.state = {"newest": None}
        self.load_state()

        # Read here rather than at import: .env is loaded after the
        # monitors are imported.
        try:
            self.INTERVAL = max(60, int(os.getenv("GAMEVAULT_INTERVAL", "600")))
        except ValueError:
            self.INTERVAL = 600

    @staticmethod
    def enabled() -> bool:
        value = os.getenv("GAMEVAULT_NEW_GAMES_ALERT", "true").strip().lower()
        return value not in {"0", "false", "no", "off"}

    def load_state(self):
        try:
            if self.STATE_FILE.exists():
                data = json.loads(self.STATE_FILE.read_text())

                if isinstance(data, dict):
                    self.state.update(data)
        except Exception as ex:
            logger.error("[LibraryMonitor] Failed to load state: %s", ex)

    def save_state(self):
        try:
            self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state, indent=4))
            temporary.replace(self.STATE_FILE)
        except Exception as ex:
            logger.error("[LibraryMonitor] Failed to save state: %s", ex)

    async def check(self):
        service = GameVaultService()

        if not service.configured:
            return

        try:
            games = await service.recent(self.READ)
        except GameVaultError as ex:
            logger.warning("[LibraryMonitor] %s", ex)
            return

        dated = [game for game in games if game["added"] is not None]

        if not dated:
            return

        newest = max(game["added"] for game in dated)
        known = self.state["newest"]

        if known is None:
            self.state["newest"] = newest.isoformat()
            self.save_state()
            return

        fresh = [game for game in dated if game["added"].isoformat() > known]

        if not fresh:
            return

        self.state["newest"] = newest.isoformat()
        self.save_state()

        # A game the bot packed itself already has its own message.
        packed = {pc_library.normalise(title) for title in tracking.recently_packed(tracking.load())}
        fresh = [game for game in fresh if pc_library.normalise(game["title"]) not in packed]

        if fresh and self.enabled():
            await self._announce(fresh)

    async def _announce(self, fresh: list[dict]) -> None:
        fresh.sort(key=lambda game: game["added"], reverse=True)
        lines = []

        for game in fresh[: self.LISTED]:
            line = f"• **{escape_markdown(game['title'])}**"

            if game["version"]:
                line += f" ({escape_markdown(game['version'])})"

            if game["size"]:
                line += f" — {format_bytes(game['size'])}"

            lines.append(line)

        if len(fresh) > self.LISTED:
            lines.append(f"…and {len(fresh) - self.LISTED} more")

        await self.notification_service.info(
            title="New Games in GameVault",
            description="\n".join(lines),
        )
