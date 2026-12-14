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
    /gamevault updates <game> look for newer releases of one game now
    /gamevault repackage <game> <torrent>
                              offer to pack a finished download as a new
                              version of a game, or as a new game when the
                              name is not in GameVault (administrators)

Reads use the GameVault user behind GAMEVAULT_API_KEY; the replies are
private. Re-indexing needs that user to be an administrator in
GameVault, and the Discord user to be one here. The track, untrack and
updates commands are for administrators too (see tracking.py and
update_monitor.py for what "followed" means).
"""

import asyncio
import functools
import io
import os

import discord
from discord import app_commands
from discord.ext import commands

import time
from pathlib import Path

from modules.gamevault import archive_versions, audit, repackage, repackage_monitor, tracking, update_engine, update_monitor
from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
from modules.gamevault.update_view import UpdatesView, describe
from modules.torrents import pc_library
from modules.torrents.qbittorrent_service import QBittorrentService
from modules.torrents.release_name import pc_title
from utils import theme, time_window
from utils.embed_models import EmbedField
from utils.embeds import create_embed
from utils.formatting import format_bytes
from utils.logger import logger


GAME_EMOJI = "🎮"
SHOWN = 10



# One search of Jackett can take a few minutes (every indexer may need up
# to two minutes); past this the reply says so instead of hanging.
SEARCH_TIMEOUT = 600


def guarded(command):
    """
    Answer something whatever goes wrong in a command.

    A command that defers and then fails leaves Discord on "thinking"
    until it gives up with "The application did not respond". This logs
    the error and says so in the reply instead.
    """

    @functools.wraps(command)
    async def wrapper(self, interaction: discord.Interaction, *args, **kwargs):
        try:
            await command(self, interaction, *args, **kwargs)
        except Exception as ex:
            logger.exception("[GameVault] %s failed: %s", command.__name__, ex)
            message = (
                f"Something went wrong ({type(ex).__name__}). "
                "The bot's log has the details."
            )

            try:
                if interaction.response.is_done():
                    await interaction.followup.send(message, ephemeral=True)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
            except Exception:
                logger.exception("[GameVault] The error could not be reported either.")

    return wrapper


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


def starts_text(now: bool = False) -> str:
    """When automatic packing starts, for a reply: right away, or when the window opens."""
    span = repackage_monitor.window()

    if now or span is None or repackage_monitor.window_open():
        return "within a minute"

    opens = time_window.next_start(span, repackage_monitor.now())

    return f"at {opens:%H:%M} (the packing window is {time_window.label(span)})"


def packing_report(found: list[dict], sizes: dict[str, int], window_line: str) -> str:
    """What still needs packaging, by group, as plain text."""

    def line(entry: dict) -> str:
        size = sizes.get(entry["path"])
        return f"- {entry['title']}" + (f" ({format_bytes(size)})" if size else "") + f"  [{entry['name']}]"

    groups = [
        (
            "In qBittorrent, finished (run /gamevault backlog to pack them)",
            [e for e in found if not e["extra"] and e["hash"] and e["done"]],
        ),
        (
            "Only on disk, no torrent (the bot cannot pack these: the games folder is read-only for it)",
            [e for e in found if not e["extra"] and not e["hash"]],
        ),
        ("Still downloading", [e for e in found if not e["extra"] and e["hash"] and not e["done"]]),
        ("Add-ons, not games (soundtrack, update-only, demo): left alone", [e for e in found if e["extra"]]),
    ]
    out = [window_line, ""]

    for title, entries in groups:
        if entries:
            out.append(f"{title}: {len(entries)}")
            out += [line(e) for e in entries]
            out.append("")

    if len(out) == 2:
        out.append("Nothing in the PC folder needs packaging: every entry is in GameVault.")

    return "\n".join(out).rstrip()


def audit_report(result: dict, games_dir: str, files: int) -> str:
    """What the library audit found, by kind, with paths relative to the games folder."""

    def rel(path: str) -> str:
        return os.path.relpath(path, games_dir)

    groups = [
        ("Same game at the same version more than once", [" = ".join(rel(p) for p in g) for g in result["duplicates"]]),
        ("Lower version still there next to a higher one", [rel(p) for p in result["older"]]),
        ("No type tag in the name (W_P, W_S, L_P ...)", [rel(p) for p in result["untagged"]]),
        ("No real version in the name (none, or only a placeholder like v1.0.0)", [rel(p) for p in result["unversioned"]]),
        ("Left-over .partial files (a pack in progress is listed too)", [rel(p) for p in result["partial"]]),
        ("Empty folders", [rel(p) for p in result["empty"]]),
    ]
    out = [f"Library audit: {files} archives looked at. Nothing was changed.", ""]
    found = False

    for title, lines in groups:
        if lines:
            found = True
            out.append(f"{title}: {len(lines)}")
            out += [f"- {line}" for line in lines]
            out.append("")

    if not found:
        out.append("Nothing to report: every archive has a type tag and a version, and none is there twice.")

    return "\n".join(out).rstrip()


VERSIONS_CAP = 60


def versions_report(rows: list[dict], games_dir: str, total: int) -> str:
    """
    The real version found inside each archive that has none in its name, with
    the name it would get. rows: {"path", "hints", "readable"}.
    """
    found = [r for r in rows if r["hints"]]
    unread = [r for r in rows if not r["readable"]]
    empty = [r for r in rows if r["readable"] and not r["hints"]]
    out = [
        f"Versions found inside the archives: {len(found)} of {len(rows)} looked at"
        + (f" (the first {VERSIONS_CAP} of {total}; run it again after renaming)." if total > len(rows) else ".")
        + " Nothing was changed.",
        "",
    ]

    for row in found:
        name = os.path.basename(row["path"])
        best = row["hints"][0]
        out.append(os.path.relpath(row["path"], games_dir))
        out.append(f"  found {best['label']} in \"{best['where']}\"")

        if len(row["hints"]) > 1:
            others = ", ".join(f"{h['label']} (\"{h['where']}\")" for h in row["hints"][1:4])
            out.append(f"  also: {others}")

        out.append(f"  rename to: {archive_versions.suggest(name, best['tag'])}")
        out.append("")

    for title, rest in (
        ("No version in the names inside (look it up by hand)", empty),
        ("Could not be read (7-Zip missing, damaged, or too slow)", unread),
    ):
        if rest:
            out.append(f"{title}: {len(rest)}")
            out += [f"- {os.path.relpath(r['path'], games_dir)}" for r in rest]
            out.append("")

    if not rows:
        out.append("Every archive has a version in its name.")

    return "\n".join(out).rstrip()


class PackingView(discord.ui.View):
    """The button under /gamevault packing while the packing window is closed."""

    def __init__(self):
        super().__init__(timeout=600)

        button = discord.ui.Button(
            label=f"Start waiting jobs now ({repackage_monitor.OVERRIDE_HOURS} h)", style=discord.ButtonStyle.secondary
        )
        button.callback = self._press
        self.add_item(button)

    async def _press(self, interaction: discord.Interaction):
        if not _is_admin(interaction.user):
            await interaction.response.send_message("Only administrators can do that.", ephemeral=True)
            return

        self.stop()
        state = tracking.load()
        state["pack_now"] = int(time.time())
        tracking.save(state)
        await interaction.response.edit_message(
            content=(
                f"The packing window is ignored for the next {repackage_monitor.OVERRIDE_HOURS} hours: "
                "queued jobs start within a minute."
            ),
            view=None,
        )


class BacklogView(discord.ui.View):
    """The confirmation under /gamevault backlog."""

    def __init__(self, jobs: list[tuple[dict, str, str]]):
        super().__init__(timeout=600)

        self.jobs = jobs
        count = f"{len(jobs)} game{'s' if len(jobs) != 1 else ''}"
        waits = repackage_monitor.window() is not None and not repackage_monitor.window_open()
        first = discord.ui.Button(
            label=f"Pack {count}" + (" in the window" if waits else ""), style=discord.ButtonStyle.danger
        )
        first.callback = functools.partial(self._press, now=False)
        self.add_item(first)

        if waits:
            now = discord.ui.Button(label=f"Pack {count} now", style=discord.ButtonStyle.secondary)
            now.callback = functools.partial(self._press, now=True)
            self.add_item(now)

    async def _press(self, interaction: discord.Interaction, now: bool = False):
        if not _is_admin(interaction.user):
            await interaction.response.send_message("Only administrators can do that.", ephemeral=True)
            return

        self.stop()
        state = tracking.load()

        for torrent, title, key in self.jobs:
            digest = str(torrent["hash"]).lower()
            tracking.mark_downloaded(
                state,
                key,
                {"hash": digest, "name": torrent.get("name", ""), "manual": True, "new": True, "start": True, "now": now},
            )
            state["games"][key]["title"] = title
            state["offered"] = [h for h in state["offered"] if h != digest]
            state["skipped"] = [h for h in state["skipped"] if h != digest]
            state["repackaged"].pop(digest, None)

        tracking.save(state)
        await interaction.response.edit_message(
            content=(
                f"Queued {len(self.jobs)} download{'s' if len(self.jobs) != 1 else ''}. "
                f"They are packed one after the other, starting {starts_text(now)}; "
                "each one posts its own result in the alert channel."
            ),
            view=None,
        )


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
    @guarded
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
    @guarded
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
    @guarded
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
    @guarded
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
    def _matches(entries: dict, key: str) -> list[str]:
        """The keys of the games called `key` (already normalised), exactly or by its words."""
        if key in entries:
            return [key]

        words = key.split()

        return [k for k in entries if all(word in k.split() for word in words)]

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
    @guarded
    async def track(self, interaction: discord.Interaction, game: str):
        await self._set_mode(interaction, game, "pinned", "Following")

    @gamevault.command(
        name="untrack",
        description="Stop following a game's updates, even if you are playing it.",
    )
    @app_commands.describe(game="The game, as listed in GameVault.")
    @guarded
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
    @guarded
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
        description="Look for newer releases of a game now.",
    )
    @app_commands.describe(game="The game, as listed in GameVault.")
    @guarded
    async def updates(self, interaction: discord.Interaction, game: str):
        if not await self._admin_only(interaction):
            return

        if not update_monitor.jackett_configured():
            await interaction.response.send_message(
                "Update checks need JACKETT_URL and JACKETT_API_KEY.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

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
            checks, _entries, _torrents, _tracked = await asyncio.wait_for(
                update_monitor.collect(keys), timeout=SEARCH_TIMEOUT
            )
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return
        except asyncio.TimeoutError:
            await interaction.followup.send(
                f"The search took longer than {SEARCH_TIMEOUT / 60:g} minutes and was stopped. "
                "An indexer in Jackett is probably not answering.",
                ephemeral=True,
            )
            return

        found = [check for check in checks if check.candidates]
        blocks = [describe(check) for check in found[:10]]

        # Always say what was looked at, even when nothing is newer.
        one = checks[0]
        blocks.append(
            f"Searched `{one.searched}`: {one.matched} matching release(s)"
            + (f", search failed ({one.error})" if one.error else "")
            + f". You have: {one.have.describe()} (from {one.source})."
        )

        view = UpdatesView(self.bot, found) if found else None

        # discord.py raises a TypeError for view=None; leave the option out.
        extra = {"view": view} if view is not None else {}
        await interaction.followup.send(
            embed=create_embed(
                interaction=interaction,
                title=f"{GAME_EMOJI} Game updates",
                description="\n\n".join(blocks)[:4000],
                color=theme.INFO_COLOR,
            ),
            ephemeral=True,
            **extra,
        )

        if view is not None:
            view.message = await interaction.original_response()

    @updates.autocomplete("game")
    async def updates_titles(self, interaction: discord.Interaction, current: str):
        return await self._titles_for(interaction, current)

    @gamevault.command(
        name="repackage",
        description="Offer to pack a finished PC download as a new version of a game.",
    )
    @app_commands.describe(
        game="A game in GameVault, or the title of a new game.",
        torrent="A finished download in the PC category.",
        now="Pack it right away, also outside the packing window and without the button.",
    )
    @guarded
    async def repackage(self, interaction: discord.Interaction, game: str, torrent: str, now: bool = False):
        if not await self._admin_only(interaction):
            return

        if repackage_monitor.target_dir() is None and repackage_monitor.new_dir() is None:
            await interaction.response.send_message(
                "Repackaging is off: set GAMEVAULT_REPACKAGE_DIR (see the docs).", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            entries = await self._library()
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        title = " ".join(game.split())[:100]
        key = pc_library.normalise(title)

        if not key:
            await interaction.followup.send("Give the game's title.", ephemeral=True)
            return

        matches = self._matches(entries, key)

        if len(matches) > 1:
            await interaction.followup.send(
                f"`{discord.utils.escape_markdown(title)[:80]}` matches {len(matches)} games in GameVault. "
                "Pick one from the list, or type the full title of a new game.",
                ephemeral=True,
            )
            return

        new_game = not matches

        if matches:
            key = matches[0]
            title = entries[key]["title"]

        found = [t for t in await self._finished() if str(t.get("hash", "")).lower() == torrent.lower()]

        if not found:
            await interaction.followup.send(
                "That download is not finished or not in the PC category.", ephemeral=True
            )
            return

        digest = str(found[0]["hash"]).lower()
        state = tracking.load()
        tracking.mark_downloaded(
            state,
            key,
            {"hash": digest, "name": found[0].get("name", ""), "manual": True, "new": new_game, "start": now, "now": now},
        )
        state["games"][key]["title"] = title

        # Offer it again even when it was offered, packed or passed over before.
        state["offered"] = [h for h in state["offered"] if h != digest]
        state["skipped"] = [h for h in state["skipped"] if h != digest]
        state["repackaged"].pop(digest, None)
        tracking.save(state)

        kind = (
            "A new game, not in GameVault yet: it will be named from this title. "
            if new_game
            else ""
        )

        if repackage.resemblance(title, found[0].get("name", "")) < repackage.RESEMBLES:
            kind += "Check the download: its name does not look like this title. "
        if now or os.getenv("GAMEVAULT_REPACKAGE_AUTO", "false").strip().lower() in ("1", "true", "yes", "on"):
            then = f"The packing starts {starts_text(now)}; the result is posted in the alert channel."
        else:
            what = "New Game Downloaded" if new_game else "Update Downloaded"
            then = f"Within a minute \"{what}\" appears in the alert channel with the button that packs it."

        await interaction.followup.send(
            f"{kind}**{discord.utils.escape_markdown(title)}**: "
            f"`{found[0].get('name', '')[:120]}` is queued. {then}",
            ephemeral=True,
        )

    @gamevault.command(
        name="backlog",
        description="Pack every finished PC download that GameVault does not have yet.",
    )
    @guarded
    async def backlog(self, interaction: discord.Interaction):
        if not await self._admin_only(interaction):
            return

        if repackage_monitor.new_dir() is None:
            await interaction.response.send_message(
                "Set GAMEVAULT_REPACKAGE_NEW_DIR first (see the docs).", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            entries = await self._library()
            torrents = await self._finished()
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        state = tracking.load()
        jobs = []

        for torrent in sorted(torrents, key=lambda t: str(t.get("name", "")).lower()):
            name = str(torrent.get("name", ""))
            title = pc_title(name)
            key = pc_library.normalise(title)
            packed = str(state["repackaged"].get(str(torrent.get("hash", "")).lower(), {}).get("status", ""))

            if not key or packed.startswith("packed") or repackage.is_extra(name) or any(pc_library.matches(e["title"], name) for e in entries.values()):
                continue

            jobs.append((torrent, title, key))

        if not jobs:
            await interaction.followup.send(
                "Nothing to pack: every finished PC download is already in GameVault.", ephemeral=True
            )
            return

        lines = [
            f"- **{discord.utils.escape_markdown(title[:50])}** `{repackage_monitor.tag_for(t.get('name', ''), t.get('completion_on', 0))}`"
            f" ({format_bytes(int(t.get('size', 0) or 0))})"
            for t, title, _key in jobs[:15]
        ]

        if len(jobs) > 15:
            lines.append(f"...and {len(jobs) - 15} more")

        total = sum(int(t.get("size", 0) or 0) for t, _title, _key in jobs)
        removal = (
            "Each unpacked download is removed from qBittorrent after it is packed."
            if repackage_monitor._flag("GAMEVAULT_REPACKAGE_DELETE_SOURCE", "true")
            else "The downloads are kept."
        )

        await interaction.followup.send(
            f"{len(jobs)} finished downloads are not in GameVault ({format_bytes(total)}):\n"
            + "\n".join(lines)
            + f"\nThey are packed one at a time into the new-game folder, starting {starts_text()}. {removal}",
            view=BacklogView(jobs),
            ephemeral=True,
        )

    @gamevault.command(
        name="packing",
        description="Show what in the PC folder still needs packaging, and the packing window.",
    )
    @guarded
    async def packing(self, interaction: discord.Interaction):
        if not await self._admin_only(interaction):
            return

        games_dir = os.getenv("PC_GAMES_DIR", "").strip()

        if not games_dir:
            await interaction.response.send_message("PC_GAMES_DIR is not set (see the docs).", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        try:
            entries = await self._library()
            service = QBittorrentService()

            try:
                torrents = [
                    t for t in await service.get_torrents(category=repackage_monitor.CATEGORY)
                ]
            finally:
                await service.close()
        except GameVaultError as ex:
            await interaction.followup.send(str(ex), ephemeral=True)
            return

        found = await asyncio.to_thread(
            repackage.scan_pc_folder, games_dir, [e["title"] for e in entries.values()], torrents
        )

        # Sizes only for the entries that are listed, and not for add-ons.
        sizes: dict[str, int] = {}

        for entry in [e for e in found if not e["extra"]][:40]:
            try:
                sizes[entry["path"]] = (await asyncio.to_thread(repackage.source_stats, Path(entry["path"])))[1]
            except OSError:
                pass

        state = tracking.load()
        span = repackage_monitor.window()

        if span is None:
            window_line = "Packing window: none, packing starts at any time."
        elif time_window.inside(span, repackage_monitor.now()):
            window_line = f"Packing window: {time_window.label(span)}, open now."
        elif repackage_monitor.window_open(state):
            window_line = f"Packing window: {time_window.label(span)}, closed, but overridden for now."
        else:
            opens = time_window.next_start(span, repackage_monitor.now())
            window_line = f"Packing window: {time_window.label(span)}, closed; the next one opens at {opens:%H:%M}."

        text = packing_report(found, sizes, window_line)
        waits = span is not None and not repackage_monitor.window_open(state)
        extra = {"view": PackingView()} if waits else {}

        if len(text) > 1800:
            head = text.splitlines()[0]
            await interaction.followup.send(
                f"{head}\nThe list is long, so it is attached.",
                file=discord.File(io.BytesIO(text.encode("utf-8")), filename="needs-packaging.txt"),
                ephemeral=True,
                **extra,
            )
            return

        await interaction.followup.send(text, ephemeral=True, **extra)

    @gamevault.command(
        name="audit",
        description="Look through the library folders for naming problems, duplicates and leftovers.",
    )
    @guarded
    async def audit(self, interaction: discord.Interaction):
        if not await self._admin_only(interaction):
            return

        games_dir = os.getenv("PC_GAMES_DIR", "").strip()

        if not games_dir:
            await interaction.response.send_message("PC_GAMES_DIR is not set (see the docs).", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        scanned = await asyncio.to_thread(audit.scan, games_dir)
        text = audit_report(audit.audit(scanned), games_dir, len(scanned["files"]))

        if len(text) > 1800:
            head = text.splitlines()[0]
            await interaction.followup.send(
                f"{head}\nThe list is long, so it is attached.",
                file=discord.File(io.BytesIO(text.encode("utf-8")), filename="library-audit.txt"),
                ephemeral=True,
            )
            return

        await interaction.followup.send(text, ephemeral=True)

    @gamevault.command(
        name="versions",
        description="Look inside archives that have no version in the name for the real one.",
    )
    @guarded
    async def versions(self, interaction: discord.Interaction):
        if not await self._admin_only(interaction):
            return

        games_dir = os.getenv("PC_GAMES_DIR", "").strip()

        if not games_dir:
            await interaction.response.send_message("PC_GAMES_DIR is not set (see the docs).", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        def work():
            scanned = audit.scan(games_dir)
            missing = audit.audit(scanned)["unversioned"]
            rows = []

            for path in missing[:VERSIONS_CAP]:
                names = archive_versions.member_names(path)
                rows.append({"path": path, "readable": names is not None, "hints": archive_versions.hints(names or [])})

            return rows, len(missing)

        rows, total = await asyncio.to_thread(work)
        text = versions_report(rows, games_dir, total)

        if len(text) > 1800:
            head = text.splitlines()[0]
            await interaction.followup.send(
                f"{head}\nThe list is long, so it is attached.",
                file=discord.File(io.BytesIO(text.encode("utf-8")), filename="versions-found.txt"),
                ephemeral=True,
            )
            return

        await interaction.followup.send(text, ephemeral=True)

    async def _finished(self) -> list[dict]:
        """Finished downloads in the PC category."""
        service = QBittorrentService()

        try:
            torrents = await service.get_torrents(category=repackage_monitor.CATEGORY)
        finally:
            await service.close()

        return [t for t in torrents if repackage_monitor.complete(t)]

    @repackage.autocomplete("game")
    async def repackage_games(self, interaction: discord.Interaction, current: str):
        choices = await self._titles_for(interaction, current)
        typed = " ".join(current.split())[:100]

        # Free text is allowed: a title that is not in GameVault is a new game.
        if typed and typed.lower() not in [c.value.lower() for c in choices]:
            choices = [app_commands.Choice(name=f"New game: {typed}"[:100], value=typed)] + choices[:24]

        return choices

    @repackage.autocomplete("torrent")
    async def repackage_torrents(self, interaction: discord.Interaction, current: str):
        if not _is_admin(interaction.user):
            return []

        try:
            torrents = await self._finished()
        except Exception:
            return []

        wanted = current.strip().lower()
        torrents = sorted(torrents, key=lambda t: t.get("completion_on", 0), reverse=True)

        # Light filtering by the game already typed: downloads that look like
        # it come first and are all that is listed; when none does, everything
        # is, so a title that differs from the release name still works.
        game = getattr(getattr(interaction, "namespace", None), "game", None)

        if isinstance(game, str) and game.strip():
            scored = [(repackage.resemblance(game, str(t.get("name", ""))), t) for t in torrents]
            similar = sorted((x for x in scored if x[0] >= repackage.RESEMBLES), key=lambda x: -x[0])

            if similar:
                torrents = [t for _score, t in similar]

        return [
            app_commands.Choice(name=str(t.get("name", ""))[:100], value=str(t["hash"]).lower())
            for t in torrents
            if wanted in str(t.get("name", "")).lower()
        ][:25]


async def setup(bot: commands.Bot):
    await bot.add_cog(GameVaultCog(bot))
