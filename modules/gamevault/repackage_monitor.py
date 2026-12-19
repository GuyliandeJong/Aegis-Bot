"""Packs a finished update download for GameVault, and clears up after it."""

import asyncio
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import discord

from core.base_monitor import BaseMonitor
from modules.gamevault import repackage, tracking, update_engine, versions
from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
from modules.torrents import pc_library
from modules.torrents.qbittorrent_service import QBittorrentService
from modules.torrents.release_name import pc_title
from utils import time_window
from utils import open_messages
from utils.formatting import format_bytes
from utils.logger import logger
from utils.open_messages import ExpiringView


CATEGORY = "PC"

# Background jobs are kept so they are not collected before they finish.
_tasks: set[asyncio.Task] = set()


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _find_file(roots: list[Path], name: str, depth: int = 3) -> Path | None:
    """A plain file called `name` up to `depth` folders below one of `roots`, else None."""
    for root in roots:
        try:
            base = root.resolve()
        except OSError:
            continue

        for folder, dirs, files in os.walk(base):
            if len(Path(folder).relative_to(base).parts) >= depth:
                dirs.clear()

            if name in files:
                path = Path(folder) / name

                if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(base):
                    return path

    return None


# How long "pack now" ignores the packing window.
OVERRIDE_HOURS = 6

_window_warned = False


def now() -> datetime:
    """The local time; the checks replace it."""
    return datetime.now()


def window() -> tuple[int, int] | None:
    """GAMEVAULT_REPACKAGE_WINDOW as (start, end) minutes after midnight; None: any time."""
    global _window_warned

    value = os.getenv("GAMEVAULT_REPACKAGE_WINDOW", "").strip()

    if not value:
        return None

    span = time_window.parse(value)

    if span is None and not _window_warned:
        _window_warned = True
        logger.warning("[GameVault] GAMEVAULT_REPACKAGE_WINDOW=%r is not a window like 02:00-04:00; packing is allowed at any time.", value)

    return span


def window_open(state: dict | None = None) -> bool:
    """Whether automatic packing may start now: inside the window, no window, or overridden."""
    span = window()

    if span is None or time_window.inside(span, now()):
        return True

    pressed = (state if state is not None else tracking.load()).get("pack_now", 0) or 0

    return time.time() - pressed < OVERRIDE_HOURS * 3600


def target_dir() -> Path | None:
    """GAMEVAULT_REPACKAGE_DIR as the bot sees it; None when off."""
    value = os.getenv("GAMEVAULT_REPACKAGE_DIR", "").strip()

    return Path(value) if value else None


def new_dir() -> Path | None:
    """GAMEVAULT_REPACKAGE_NEW_DIR as the bot sees it: where archives of new games go."""
    value = os.getenv("GAMEVAULT_REPACKAGE_NEW_DIR", "").strip()

    return Path(value) if value else None


def complete(torrent: dict) -> bool:
    return torrent.get("category") == CATEGORY and float(torrent.get("progress", 0) or 0) >= 1.0


def map_source(content_path: str, save_root: str | None, games_dir: str) -> Path:
    """
    Where a finished download is for the bot: qBittorrent's path below
    the PC category's save path, moved under PC_GAMES_DIR. When that
    does not match, the last part of the path is tried under PC_GAMES_DIR.
    """
    content = Path(content_path)
    base = Path(games_dir)

    if save_root:
        try:
            return base / content.relative_to(save_root)
        except ValueError:
            pass

    return base / content.name


def tag_for(name: str, completed_on: float) -> str:
    """The version tag of an update: its version, else its build, else the date."""
    found_versions, builds = versions.versions_in(name)
    real = [v for v in found_versions if v not in versions.PLACEHOLDERS]

    if real:
        return repackage.version_tag("v" + ".".join(str(n) for n in max(real)))

    if builds:
        return repackage.version_tag(f"build {max(builds)}")

    day = datetime.fromtimestamp(completed_on or time.time(), timezone.utc)

    return f"v{day:%Y.%m.%d}"


class RepackageView(ExpiringView):
    """The button under 'Update Downloaded'."""

    def __init__(self, monitor, job: dict, label: str = "Repackage for GameVault"):
        super().__init__(timeout=24 * 60 * 60)

        self.monitor = monitor
        self.job = job
        self.message = None
        button = discord.ui.Button(label=label, style=discord.ButtonStyle.success)
        button.callback = self._press
        self.add_item(button)

    async def _press(self, interaction: discord.Interaction):
        permissions = getattr(interaction.user, "guild_permissions", None)

        if not (permissions and permissions.administrator):
            await interaction.response.send_message(
                "Only administrators can repackage a game.", ephemeral=True
            )
            return

        self.stop()
        self.monitor.start({**self.job, "now": True})
        await interaction.response.send_message(
            f"Packing **{discord.utils.escape_markdown(self.job['title'])}** now. "
            "The result is posted here when it is done; a big game takes a while.",
            ephemeral=True,
        )

        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class RepackageMonitor(BaseMonitor):
    """
    Every minute looks for finished PC downloads that are updates and
    offers to pack them: "Update Downloaded" with a button. With
    GAMEVAULT_REPACKAGE_AUTO=true the packing starts without the button.

    An update download is one the bot added for an update (automatic
    download), or one that finished after the bot announced an update
    for a game it follows and whose name matches that game.

    Packing (run_job) writes one archive into GAMEVAULT_REPACKAGE_DIR,
    named after the file already in GameVault with only the version
    replaced; checks it; waits until GameVault lists it; and then, with
    GAMEVAULT_REPACKAGE_DELETE_SOURCE (default true), removes the
    torrent and its files through qBittorrent. If anything fails the
    download is left alone and a warning says why.

    Off until GAMEVAULT_REPACKAGE_DIR is set.
    """

    INTERVAL = 60
    TIMEOUT = 300

    # How long to wait for GameVault to list the new archive, and how
    # long between looks; one re-index is asked for after the first miss.
    # The progress message appears after PROGRESS_FIRST seconds (a small pack
    # needs none) and is edited every PROGRESS_EVERY seconds.
    PROGRESS_FIRST = 15
    PROGRESS_EVERY = 20

    # GameVault matches metadata a while after it lists a game: the first look is after
    # META_WAIT seconds, and a game that still has none after META_GIVE_UP is reported.
    META_WAIT = 300
    META_GIVE_UP = 1800

    LISTED_TRIES = 20
    LISTED_WAIT = 30

    def __init__(self, notification_service):
        self.notification_service = notification_service
        self._lock = asyncio.Lock()
        self._running: set[str] = set()

    @staticmethod
    def enabled() -> bool:
        return target_dir() is not None or new_dir() is not None

    def start(self, job: dict) -> None:
        if job["hash"] in self._running:
            return

        self._running.add(job["hash"])
        task = asyncio.create_task(self._guarded(job))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)

    async def _guarded(self, job: dict) -> None:
        try:
            async with self._lock:
                # A job queued inside the window does not start after it closed,
                # unless it was asked for by hand; check() picks it up again.
                if not job.get("now") and not window_open():
                    state = tracking.load()
                    state["offered"] = [h for h in state["offered"] if h != job["hash"]]
                    tracking.save(state)
                    logger.info("[GameVault] %s waits for the packing window.", job.get("title"))
                    return

                await self.run_job(job)
        except Exception as ex:
            logger.exception("[GameVault] Repackaging crashed: %s", ex)
            await self._failed(job, "unexpected error, see the bot log")
        finally:
            self._running.discard(job["hash"])

    # ------------------------------------------------------------
    # Finding downloads to pack
    # ------------------------------------------------------------

    async def check(self):
        if not self.enabled() or not GameVaultService().configured:
            return

        await self._check_metadata()

        service = QBittorrentService()

        try:
            torrents = await service.get_torrents(category=CATEGORY)
        finally:
            await service.close()

        state = tracking.load()
        known = set(state["offered"]) | set(state["repackaged"]) | set(state["skipped"]) | self._running
        fresh = [t for t in torrents if complete(t) and str(t.get("hash", "")).lower() not in known]

        if not fresh:
            return

        jobs = []
        loose = []

        for torrent in fresh:
            job = self._job_for(torrent, state)

            if job:
                jobs.append(job)
            else:
                loose.append(torrent)

        if loose and new_dir() is not None:
            jobs += await self._new_games(loose, state)

        if not jobs:
            tracking.save(state)
            return

        opened = window_open(state)

        for job in jobs:
            # "start": queued by /gamevault backlog, which was confirmed already.
            if job.get("start") or _flag("GAMEVAULT_REPACKAGE_AUTO", "false"):
                # Outside the packing window it stays as it is and is looked at again each minute.
                if not (opened or job.get("now")):
                    continue

                state["offered"].append(job["hash"])
                self.start(job)
                continue

            await self._offer(job, state)

        tracking.save(state)

    async def _check_metadata(self) -> None:
        """
        Look at the GameVault metadata of the new games the bot packed, once it has had
        time to match them, and say so once when something is wrong. A field GameVault
        does not report is not a problem; a game that disappeared is dropped after an hour.
        """
        state = tracking.load()

        if not state["meta"]:
            return

        try:
            library = await GameVaultService().library()
        except GameVaultError:
            return

        by_file = {os.path.basename(update_engine.game_path(g)): g for g in library}
        looked = list(state["meta"])
        keep = []
        wanted = time.time()

        for item in looked:
            age = wanted - item["since"]
            game = by_file.get(item["archive"])

            if age < self.META_WAIT or game is None:
                if age < 3600:
                    keep.append(item)

                continue

            ready, problems = repackage.metadata_problems(item["title"], game)

            if not ready and age < self.META_GIVE_UP:
                keep.append(item)
                continue

            if problems:
                await self.notification_service.warning(
                    title="Check the GameVault Metadata",
                    description=(
                        f"**{discord.utils.escape_markdown(item['title'])}** (`{item['archive']}`): "
                        + "; ".join(problems)
                        + ".\nOpen the game in GameVault and correct its metadata, or rename the archive "
                        "so the title is easier to match."
                    ),
                )

        # Games packed while this ran stay in the list; the ones looked at and done leave it.
        state = tracking.load()
        state["meta"] = [m for m in state["meta"] if m not in looked or m in keep]
        tracking.save(state)

    async def _new_games(self, torrents: list[dict], state: dict) -> list[dict]:
        """
        Jobs for finished downloads of games GameVault does not have. Only
        downloads that finished after this was switched on count, so the
        downloads already there are not all packed at once.
        """
        if not state["new_since"]:
            state["new_since"] = int(time.time())

            return []

        recent = [t for t in torrents if float(t.get("completion_on", 0) or 0) >= state["new_since"]]
        old = [t for t in torrents if t not in recent]
        state["skipped"] = (state["skipped"] + [str(t.get("hash", "")).lower() for t in old])[-500:]

        if not recent:
            return []

        try:
            entries = update_engine.group_library(await GameVaultService().library())
        except GameVaultError as ex:
            logger.info("[GameVault] New games not checked: %s", ex)

            return []

        jobs = []

        for torrent in recent:
            name = torrent.get("name", "")
            digest = str(torrent.get("hash", "")).lower()
            title = pc_title(name)
            key = pc_library.normalise(title)

            # Already there (an older version, or a game the bot does not follow), or
            # not a game at all (an update-only release, a soundtrack): leave it alone.
            if not key or repackage.is_extra(name) or any(pc_library.matches(entry["title"], name) for entry in entries.values()):
                state["skipped"].append(digest)
                continue

            jobs.append({
                "hash": digest,
                "key": key,
                "title": title,
                "torrent": name,
                "tag": tag_for(name, torrent.get("completion_on", 0)),
                "content_path": torrent.get("content_path", ""),
                "size": int(torrent.get("size", 0) or 0),
                "new": True,
            })

        del state["skipped"][:-500]

        return jobs

    def _job_for(self, torrent: dict, state: dict) -> dict | None:
        """The job for a finished torrent, or None when it is not an update."""
        digest = str(torrent.get("hash", "")).lower()
        name = torrent.get("name", "")
        key = None
        is_new = False
        start = False
        now_flag = False

        for game_key, game in state["games"].items():
            if digest in game.get("downloads", {}):
                key = game_key
                is_new = bool(game["downloads"][digest].get("new"))
                start = bool(game["downloads"][digest].get("start"))
                now_flag = bool(game["downloads"][digest].get("now"))
                break

        if key is None:
            for game_key, game in state["games"].items():
                announced = game.get("announced_at") or 0
                # Added after the update was announced (an hour of slack).
                after = announced > 0 and torrent.get("added_on", 0) >= announced - 3600

                if game.get("title") and after and pc_library.matches(game["title"], name):
                    key = game_key
                    break

        if key is None:
            return None

        title = state["games"][key].get("title") or name

        return {
            "hash": digest,
            "key": key,
            "title": title,
            "torrent": name,
            "tag": tag_for(name, torrent.get("completion_on", 0)),
            "content_path": torrent.get("content_path", ""),
            "size": int(torrent.get("size", 0) or 0),
            "new": is_new,
            "start": start,
            "now": now_flag,
        }

    async def _offer(self, job: dict, state: dict) -> None:
        state["offered"].append(job["hash"])
        del state["offered"][:-200]
        view = RepackageView(self, job)
        what = "New Game Downloaded" if job.get("new") else "Update Downloaded"
        result = "lists it as a new game" if job.get("new") else "lists it as a new version"
        view.message = await self.notification_service.info(
            title=what,
            description=(
                f"**{discord.utils.escape_markdown(job['title'])}**: `{job['torrent'][:120]}` "
                f"has finished ({format_bytes(job['size'])}). Pack it as `{job['tag']}` "
                f"so GameVault {result}? The unpacked download is removed "
                "afterwards when GAMEVAULT_REPACKAGE_DELETE_SOURCE is on."
            ),
            exempt=True,
            view=view,
        )

    # ------------------------------------------------------------
    # Packing
    # ------------------------------------------------------------

    async def run_job(self, job: dict) -> None:
        """Pack one download. Never deletes anything unless GameVault lists the result."""
        # A new game goes in its own folder under GAMEVAULT_REPACKAGE_NEW_DIR (like the games in
        # the library); without that setting, and for updates, in GAMEVAULT_REPACKAGE_DIR.
        nd = new_dir() if job.get("new") else None
        folder = nd / repackage.folder_name(job["title"]) if nd is not None else target_dir()
        games_dir = os.getenv("PC_GAMES_DIR", "").strip()

        if folder is None or not games_dir:
            await self._failed(
                job,
                "GAMEVAULT_REPACKAGE_DIR and PC_GAMES_DIR must both be set"
                if not job.get("new")
                else "GAMEVAULT_REPACKAGE_NEW_DIR (or GAMEVAULT_REPACKAGE_DIR) and PC_GAMES_DIR must both be set",
            )
            return

        service = QBittorrentService()

        try:
            save_root = await service.get_storage_path(CATEGORY)
        finally:
            await service.close()

        source = map_source(job["content_path"], save_root, games_dir)

        try:
            inside = source.resolve().is_relative_to(Path(games_dir).resolve())
        except OSError:
            inside = False

        if not inside:
            await self._failed(job, "the download is not inside PC_GAMES_DIR")
            return

        if not source.exists():
            await self._failed(
                job,
                f"the download is not at `{source}` inside the bot's container; "
                "PC_GAMES_DIR must be the folder qBittorrent saves PC downloads in",
            )
            return

        gamevault = GameVaultService()

        try:
            library = await gamevault.library()
        except GameVaultError as ex:
            await self._failed(job, str(ex))
            return

        entries = update_engine.group_library(library)
        entry = entries.get(job["key"])
        own = [os.path.basename(f) for f in (entry["files"] if entry else [])]
        every = [os.path.basename(update_engine.game_path(g)) for g in library]

        try:
            ext = repackage.pick_format(own or every, os.getenv("GAMEVAULT_REPACKAGE_FORMAT", "auto"))
            existing = next((n for n in own if os.path.splitext(n)[1].lower() in repackage.FORMATS), None)
            installer = repackage.installer_set(source)
            name = (
                repackage.new_game_name(job["title"], job["tag"], ext, installer)
                if job.get("new")
                else repackage.new_name(existing, job["title"], job["tag"], ext, installer)
            )
            if nd is not None:
                folder.mkdir(parents=True, exist_ok=True)

            final = folder / name
            partial = folder / (name + repackage.PARTIAL)

            if final.exists() or partial.exists():
                raise repackage.RepackageError(f"`{name}` already exists in the target folder.")

            files, size = await asyncio.to_thread(repackage.source_stats, source)

            if not files:
                raise repackage.RepackageError("the download holds no files")

            await asyncio.to_thread(repackage.check_space, folder, size)
            compress = _flag("GAMEVAULT_REPACKAGE_COMPRESS", "false")

            self._progress_message = None
            progress = asyncio.create_task(self._progress(job, partial, size))

            try:
                await asyncio.to_thread(repackage.build, source, partial, compress)
                await self._stop_progress(progress, "Checking the archive")
                await asyncio.to_thread(repackage.verify, partial, files, size)
                partial.rename(final)
            finally:
                partial.unlink(missing_ok=True)
                await self._stop_progress(progress)
        except repackage.RepackageError as ex:
            await self._failed(job, str(ex))
            return
        except OSError as ex:
            await self._failed(job, f"a file operation failed ({type(ex).__name__})")
            return

        state = tracking.load()
        tracking.mark_packed(state, job["title"])
        tracking.save(state)

        # Ask GameVault to read its folder now, instead of waiting for its own schedule.
        asked = await self._reindex(gamevault)
        listed = await self._wait_listed(gamevault, name, asked)

        state = tracking.load()
        state["repackaged"][job["hash"]] = {
            "status": "packed" if listed else "packed, not listed yet",
            "archive": name,
            "title": job["title"],
            "time": int(time.time()),
        }
        if listed and job.get("new"):
            state["meta"].append({"archive": name, "title": job["title"], "since": int(time.time())})
            del state["meta"][:-50]

        tracking.save(state)

        if not listed:
            await self.notification_service.warning(
                title="Repackaged, Not Listed Yet",
                description=(
                    f"**{discord.utils.escape_markdown(job['title'])}** is packed as `{name}` "
                    f"({format_bytes(final.stat().st_size)}), but GameVault does not list it yet. "
                    "The download was kept. Run `/gamevault reindex`, or check the folder GameVault reads."
                ),
            )
            return

        gone, left, would = await self._remove_older(name, own)
        removed = await self._remove_source(job)
        fresh = bool(job.get("new"))
        await self.notification_service.success(
            title="New Game in GameVault" if fresh else "New Version in GameVault",
            description=(
                f"**{discord.utils.escape_markdown(job['title'])}** `{job['tag']}` is in GameVault as "
                f"`{name}` ({format_bytes(final.stat().st_size)}). "
                + ("Install it from the GameVault app.\n" if fresh else "Update it from the GameVault app. Older versions stay.\n")
                + ("The unpacked download was removed from qBittorrent." if removed else "The download was kept.")
                + "".join(f"\nRemoved the older version `{n}`." for n in gone)
                + "".join(f"\nWould remove the older version `{n}` (GAMEVAULT_REPACKAGE_DELETE_OLD=dry)." for n in would)
                + "".join(f"\nKept the older version `{n}`: it is not in a folder the bot may write to." for n in left)
            ),
        )

    # What the progress message says after a restart that ended the pack.
    RESTART_PACK_NOTE = (
        "The bot restarted while this was packing, so it did not finish. A file "
        "ending in `.partial` may be left in the game's folder: remove it, or "
        "check it by hand, before `/gamevault backlog` packs the game again."
    )

    _progress_job: dict | None = None

    @staticmethod
    def _progress_owner(job: dict | None) -> str:
        return f"pack:{(job or {}).get('hash', '')}"

    async def _progress(self, job: dict, partial: Path, total: int) -> None:
        """
        While an archive is written, post one message and edit it with a
        bar. It follows the size of the partial file. A failure here never
        touches the packing: a message that cannot be posted or edited is
        simply not updated.
        """
        started = time.monotonic()
        message = None
        embed = None
        self._progress_job = job

        try:
            await asyncio.sleep(self.PROGRESS_FIRST)

            while True:
                try:
                    done = partial.stat().st_size
                except OSError:
                    done = 0

                text = repackage.progress_text(done, total, time.monotonic() - started)
                title = discord.utils.escape_markdown(job["title"])

                if message is None:
                    message = await self.notification_service.info(
                        title="Packing for GameVault",
                        description=f"**{title}**\n{text}",
                        exempt=True,
                    )
                    self._progress_message = message

                    # A restart ends the pack and leaves this message as it
                    # is: at startup it is edited to say so.
                    open_messages.remember(message, note=self.RESTART_PACK_NOTE, owner=self._progress_owner(job))
                    embeds = getattr(message, "embeds", None)
                    embed = embeds[0] if embeds else None
                elif embed is not None:
                    embed.description = f"**{title}**\n{text}"
                    await message.edit(embed=embed)

                await asyncio.sleep(self.PROGRESS_EVERY)
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            logger.info("[GameVault] Progress message stopped: %s", type(ex).__name__)

    async def _stop_progress(self, task: asyncio.Task, note: str | None = None) -> None:
        """Stop the progress task; with `note` the message stays and says what is happening now, without it the message is deleted."""
        task.cancel()

        try:
            await task
        except asyncio.CancelledError:
            pass

        message = getattr(self, "_progress_message", None)

        if message is None:
            return

        try:
            if note:
                embed = message.embeds[0]
                embed.description = embed.description.split("\n")[0] + f"\n{note}"
                await message.edit(embed=embed)
            else:
                open_messages.forget(message, self._progress_owner(self._progress_job))
                await message.delete()
        except Exception as ex:
            logger.info("[GameVault] Progress message not updated: %s", type(ex).__name__)

        if not note:
            self._progress_message = None

    async def _reindex(self, gamevault: GameVaultService) -> bool:
        """Ask GameVault to re-index; False when that is not possible (it needs an administrator key)."""
        try:
            await gamevault.reindex()
        except GameVaultError as ex:
            logger.info("[GameVault] Re-index not possible: %s", ex)

            return False

        return True

    async def _wait_listed(self, gamevault: GameVaultService, name: str, asked: bool = False) -> bool:
        """Wait until GameVault lists `name`; a re-index is asked for after the first miss unless it was already."""

        for attempt in range(self.LISTED_TRIES):
            try:
                library = await gamevault.library()
            except GameVaultError:
                library = []

            if any(os.path.basename(update_engine.game_path(g)) == name for g in library):
                return True

            if not asked:
                asked = True
                await self._reindex(gamevault)

            await asyncio.sleep(self.LISTED_WAIT)

        return False

    async def _remove_older(self, name: str, own: list[str]) -> tuple[list[str], list[str], list[str]]:
        """
        With GAMEVAULT_REPACKAGE_DELETE_OLD=true, delete the lower versions
        of the game once the new archive is listed. Returns (removed, kept
        because they are not in a folder the bot may write to, would have
        been removed). Only archives named like the old versions are
        touched, only as plain files inside the repackage folders, and
        GameVault is asked to re-index afterwards. With
        GAMEVAULT_REPACKAGE_DELETE_OLD=dry nothing is deleted; the files
        that would be are returned in the last list.
        """
        mode = os.getenv("GAMEVAULT_REPACKAGE_DELETE_OLD", "false").strip().lower()
        dry = mode in {"dry", "dry-run", "preview"}

        if not dry and not _flag("GAMEVAULT_REPACKAGE_DELETE_OLD", "false"):
            return [], [], []

        older = repackage.older_versions(own, name)

        if not older:
            return [], [], []

        roots = [r for r in (target_dir(), new_dir()) if r is not None]
        gone, left, would = [], [], []

        for old in older:
            found = await asyncio.to_thread(_find_file, roots, old)

            if found is None:
                left.append(old)
                continue

            if dry:
                would.append(old)
                continue

            try:
                found.unlink()
            except OSError as ex:
                logger.warning("[GameVault] Removing the old version failed: %s", type(ex).__name__)
                left.append(old)
                continue

            gone.append(old)

            # A game folder left empty goes with its last file.
            try:
                if found.parent.resolve() not in {r.resolve() for r in roots}:
                    found.parent.rmdir()
            except OSError:
                pass

        if gone:
            await self._reindex(GameVaultService())

        return gone, left, would

    async def _remove_source(self, job: dict) -> bool:
        if not _flag("GAMEVAULT_REPACKAGE_DELETE_SOURCE", "true"):
            return False

        service = QBittorrentService()

        try:
            await service.delete_torrent(job["hash"], delete_files=True)
        except Exception as ex:
            logger.warning("[GameVault] Removing the download failed: %s", type(ex).__name__)
            return False
        finally:
            await service.close()

        return True

    async def _failed(self, job: dict, reason: str) -> None:
        reason = reason.rstrip(". ")
        state = tracking.load()
        state["repackaged"][job["hash"]] = {"status": "failed", "error": reason[:200], "time": int(time.time())}
        tracking.save(state)
        logger.warning("[GameVault] Repackaging %s failed: %s", job.get("title"), reason)
        view = RepackageView(self, job, "Try again")
        view.message = await self.notification_service.warning(
            title="Repackaging Failed",
            description=(
                f"**{discord.utils.escape_markdown(job.get('title', 'Game'))}**: {reason}.\n"
                "The download was not touched."
            ),
            exempt=True,
            view=view,
        )
