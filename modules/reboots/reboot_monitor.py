"""Alerts when the message of an update run says that a host needs a reboot."""

import json
import re
import time

import discord

from config.paths import DATA_DIR
from core.base_monitor import BaseMonitor
from utils import env
from utils.logger import logger


DEFAULT_TEXT = "Herstart nodig,Reboot required,Reboot needed"

# What can come before the text: an emoji (also written as :name: or
# <:name:id>), a list mark, spaces.
LEADING = re.compile(r"^(?:<a?:\w+:\d+>|:[\w+-]+:|\W)+")

# What a line can say after the colon when there is nothing to reboot.
NOTHING = {"", "0", "-", "no", "none", "nee", "geen"}


def wanted() -> list[str]:
    """The texts a line starts with when hosts need a reboot."""
    texts = env.text("REBOOT_TEXT") or DEFAULT_TEXT
    return [text.strip().casefold() for text in texts.split(",") if text.strip()]


def text_of(message) -> str:
    """Everything a message says, its embeds included."""
    parts = [message.content or ""]

    for embed in message.embeds:
        parts += [embed.title or "", embed.description or ""]

        for field in embed.fields:
            # The text can be the name of a field or a line in its value.
            parts += [f"{field.name}: {field.value}", field.value or ""]

    return "\n".join(parts)


def hosts_in(text: str) -> list[str]:
    """
    The hosts that need a reboot: "Herstart nodig: web, db" gives both.

    The line has to start with the text, after an emoji or a list mark, so
    "Geen herstart nodig" does not count.
    """
    found = []

    for line in text.splitlines():
        line = re.sub(r"[*`_]{2,}|`", "", line)
        line = LEADING.sub("", line)

        if not any(line.casefold().startswith(start) for start in wanted()):
            continue

        _, colon, names = line.partition(":")

        if not colon:
            names = "a host (see the message)"

        for name in names.split(","):
            name = name.strip(" .*")

            if name.casefold() not in NOTHING and name not in found:
                found.append(name)

    return found


class RebootMonitor(BaseMonitor):
    """
    Watches the messages of one Discord webhook after an update run. A run
    usually edits the same message every time, so that one can be months old
    and is remembered.

    Discord hides the text of other apps' messages from a bot without the
    message content intent. Reading them with the webhook's own URL needs no
    intent, and shows the bot nothing but what that webhook posted.

    An edit is read once the message has been quiet for a minute, because a
    run can edit it several times. It is also read at startup and every hour,
    for an edit made while the bot was not connected.

    The very first read only sets the starting point: what an old run asked
    for may have been done long ago.

    A host that was not named before gives an alert at once. The same hosts
    give another one when the message changed again, at most every 12 hours.
    """

    STATE_FILE = DATA_DIR / "reboot_monitor_state.json"

    INTERVAL = 15
    TIMEOUT = 60

    QUIET = 60
    EVERY = 60 * 60
    RETRY = 5 * 60
    REPEAT = 12 * 60 * 60

    # How many messages of the channel are looked through.
    LOOK_BACK = 100

    FAILURES_BEFORE_ALERT = 3

    def __init__(self, notification_service):
        self.notification_service = notification_service
        self.state = {"hosts": [], "alerted": 0, "seen": 0, "read": False, "failures": 0, "down": False, "messages": []}
        self.due = 0.0
        self.logged = False
        self.load_state()

        bot = notification_service.bot
        bot.add_listener(self.on_message, "on_message")
        bot.add_listener(self.on_edit, "on_raw_message_edit")

    @staticmethod
    def _now() -> float:
        return time.time()

    def load_state(self):
        try:
            if self.STATE_FILE.exists():
                data = json.loads(self.STATE_FILE.read_text())

                if isinstance(data, dict):
                    self.state.update(data)
                    # A file from before "read" was kept.
                    self.state["read"] = data.get("read", bool(data.get("seen")))
        except Exception as ex:
            logger.error("[RebootMonitor] Failed to load state: %s", ex)

    def save_state(self):
        try:
            self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state, indent=4))
            temporary.replace(self.STATE_FILE)
        except Exception as ex:
            logger.error("[RebootMonitor] Failed to save state: %s", ex)

    def _webhook(self) -> discord.Webhook:
        return discord.Webhook.from_url(
            env.text("REBOOT_WEBHOOK_URL"),
            client=self.notification_service.bot,
        )

    def _changed(self, webhook_id, message_id: int) -> None:
        """Read the messages once nothing changed for a while."""
        try:
            ours = webhook_id is not None and int(webhook_id) == self._webhook().id
        except ValueError:
            return

        if ours:
            self.due = self._now() + self.QUIET

            if message_id not in self.state["messages"]:
                self.state["messages"].append(message_id)

    async def on_message(self, message) -> None:
        self._changed(message.webhook_id, message.id)

    async def on_edit(self, payload) -> None:
        self._changed(payload.data.get("webhook_id"), payload.message_id)

    async def check(self):
        if self._now() < self.due:
            return

        # An edit during the read sets a new time, which has to stay.
        before = self.due

        try:
            hosts, changed, link = await self._read()
        except (discord.HTTPException, ValueError) as ex:
            await self._unreadable(ex)
            wait = self.RETRY
        else:
            await self._report(hosts, changed, link)
            wait = self.EVERY

        if self.due == before:
            self.due = self._now() + wait

        self.save_state()

    async def _read(self) -> tuple[list[str], float, str]:
        """(hosts that need a reboot, when that message last changed, its link)."""
        bot = self.notification_service.bot
        webhook = self._webhook()
        channel_id = (await webhook.fetch(prefer_auth=False)).channel_id
        channel = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)

        # One webhook can post under several names, so the message that
        # changed last is taken for each name.
        newest = {}
        messages = [m async for m in channel.history(limit=self.LOOK_BACK) if m.webhook_id == webhook.id]
        recent = {message.id for message in messages}

        for message_id in self.state["messages"]:
            if message_id not in recent:
                try:
                    messages.append(await webhook.fetch_message(message_id))
                except discord.NotFound:
                    continue

        for message in messages:
            changed = (message.edited_at or message.created_at).timestamp()

            if message.author.name not in newest or changed > newest[message.author.name][0]:
                newest[message.author.name] = (changed, message)

        self.state["messages"] = [message.id for _, message in newest.values()]
        hosts, last, link = [], 0.0, ""

        for changed, message in newest.values():
            named = hosts_in(text_of(await webhook.fetch_message(message.id)))
            hosts += [name for name in named if name not in hosts]

            if named and changed > last:
                last, link = changed, channel.get_partial_message(message.id).jump_url

        if not self.logged:
            self.logged = True
            logger.info(
                "[RebootMonitor] Messages read from: %s. Reboot needed: %s.",
                ", ".join(newest) or "nobody (no message of this webhook found)",
                ", ".join(hosts) or "none",
            )

        return hosts, last, link

    async def _report(self, hosts: list[str], changed: float, link: str) -> None:
        if self.state["down"]:
            await self.notification_service.recovered(
                title="Update Message Readable Again",
                resolves="reboot-monitor",
                description="Reboots that an update run asks for are seen again.",
            )

        self.state["failures"] = 0
        self.state["down"] = False

        known = self.state["hosts"]
        first, self.state["read"] = not self.state["read"], True

        if not hosts:
            if known:
                await self.notification_service.recovered(
                    title="No Reboot Needed Any More",
                    resolves="reboot",
                    description="The last update run no longer asks for a reboot.",
                )

            self.state["hosts"] = []
            return

        alerted = self.state["alerted"]
        new = [name for name in hosts if name not in known]
        # An edit that was already read does not count again later.
        again = changed > self.state["seen"] and self._now() - alerted >= self.REPEAT
        self.state["hosts"] = hosts
        self.state["seen"] = changed

        # "alerted" stays 0, so the next run alerts about the same hosts.
        if first or (not new and not again):
            return

        names = "\n".join(f"- {discord.utils.escape_markdown(name[:100])}" for name in hosts[:30])

        if len(hosts) > 30:
            names += f"\n- and {len(hosts) - 30} more"

        logger.info("[RebootMonitor] Reboot needed: %s", ", ".join(hosts))

        await self.notification_service.warning(
            title="Reboot Needed",
            problem="reboot",
            description=(
                "Restart to finish installing the updates:\n"
                f"{names}\n\n[Open the update message]({link})"
            ),
        )
        self.state["alerted"] = self._now()

    async def _unreadable(self, ex: Exception) -> None:
        # Neither error holds the URL, which is a secret.
        if isinstance(ex, discord.Forbidden):
            reason = "The bot needs View Channel and Read Message History in the channel of the update message."
        elif isinstance(ex, discord.NotFound):
            reason = "The webhook in REBOOT_WEBHOOK_URL does not exist any more, or the message was just deleted."
        elif isinstance(ex, ValueError):
            reason = "REBOOT_WEBHOOK_URL is not a Discord webhook URL."
        else:
            reason = f"Discord answered HTTP {ex.status}."

        logger.warning("[RebootMonitor] Could not read the update message: %s", reason)
        self.state["failures"] += 1

        if self.state["failures"] >= self.FAILURES_BEFORE_ALERT and not self.state["down"]:
            self.state["down"] = True
            await self.notification_service.warning(
                title="Update Message Not Readable",
                problem="reboot-monitor",
                description=f"{reason}\n\nReboots that an update run asks for are not seen until this works.",
            )
