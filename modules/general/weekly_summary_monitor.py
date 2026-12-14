"""Once a week, one message about what happened."""

import asyncio
import inspect
import json
import os
from datetime import datetime

import discord

from config.paths import DATA_DIR
from core.base_monitor import BaseMonitor
from core import activity_log, modules
from modules.gamevault import play_stats
from modules.jellyfin import watch_stats
from modules.containers import image_updates, watchtower_updates
from modules.containers.portainer_service import PortainerService
from modules.host.filesystem_service import FilesystemService
from modules.jellyfin.jellyfin_service import JellyfinService
from modules.torrents.qbittorrent_service import QBittorrentService
from modules.torrents.release_name import music_title, parse, pc_title
from utils.formatting import format_bytes, format_compact_duration
from utils.logger import logger


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

WEEK = 7 * 24 * 60 * 60


def readable_title(name, category=None) -> str:
    """
    "Inception.2010.1080p.BluRay.x265" becomes "Inception (2010)",
    "Fallout.S02E03.1080p" becomes "Fallout — S02E03"; PC and Music
    torrents get their own cleanup (modules/torrents/release_name.py).
    """
    if category == "PC":
        return pc_title(name)[:90]

    if category == "Music":
        return music_title(name)[:90]

    release = parse(name)
    title = release["title"] or str(name or "Unknown")

    if release["year"]:
        title += f" ({release['year']})"

    if release["season"] is not None:
        if release["episode"] is not None:
            title += f" — S{release['season']:02d}E{release['episode']:02d}"
        else:
            title += f" — Season {release['season']}"

    return title[:90]


class WeeklySummaryMonitor(BaseMonitor):
    """
    Posts a weekly summary in the alert channel: disk growth, torrents
    completed, titles copied from other Jellyfin servers, what was added
    to each Jellyfin server, what was watched on the primary Jellyfin
    server, and alerts.

    Disk usage is compared with the snapshot taken at the previous
    summary, so the first summary only records it.

    .env:
        WEEKLY_SUMMARY              true (default) or false
        WEEKLY_SUMMARY_DAY          monday..sunday (default sunday)
        WEEKLY_SUMMARY_HOUR         0-23 (default 10, container time)
        WEEKLY_SUMMARY_NEW_CONTENT  true (default) or false: the
                                    "New in Jellyfin" field
        WEEKLY_SUMMARY_WATCH_STATS  true (default) or false
        WEEKLY_SUMMARY_PLAY_STATS   true (default) or false: the
                                    "Played in GameVault" field

    Container updates are read from Watchtower's log through Portainer
    (modules/containers/watchtower_updates.py, WATCHTOWER_CONTAINER).
    """

    STATE_FILE = DATA_DIR / "weekly_summary_state.json"

    INTERVAL = 600

    # The global 30 seconds is too short when a Jellyfin server is slow.
    TIMEOUT = 300

    def __init__(self, notification_service):
        self.notification_service = notification_service
        self.state = {"last_run": None, "disks": {}, "since": None}
        self.load_state()

    def load_state(self):
        try:
            if self.STATE_FILE.exists():
                data = json.loads(self.STATE_FILE.read_text())

                if isinstance(data, dict):
                    self.state.update(data)
        except Exception as ex:
            logger.error("[WeeklySummary] Failed to load state: %s", ex)

    def save_state(self):
        try:
            self.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.STATE_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state, indent=4))
            temporary.replace(self.STATE_FILE)
        except Exception as ex:
            logger.error("[WeeklySummary] Failed to save state: %s", ex)

    @staticmethod
    def enabled() -> bool:
        value = os.getenv("WEEKLY_SUMMARY", "true")
        return value.strip().lower() not in {"0", "false", "no", "off"}

    @staticmethod
    def schedule() -> tuple[int, int]:
        """(weekday 0-6, hour) the summary is due."""
        day = os.getenv("WEEKLY_SUMMARY_DAY", "sunday").strip().lower()
        weekday = DAYS.index(day) if day in DAYS else 6

        try:
            hour = min(23, max(0, int(os.getenv("WEEKLY_SUMMARY_HOUR", "10"))))
        except ValueError:
            hour = 10

        return weekday, hour

    @staticmethod
    def _now() -> datetime:
        return datetime.now()

    async def check(self):
        if not self.enabled():
            return

        now = self._now()
        weekday, hour = self.schedule()
        today = now.strftime("%Y-%m-%d")

        if (
            now.weekday() != weekday
            or now.hour < hour
            or self.state.get("last_run") == today
        ):
            return

        since = self.state.get("since") or (now.timestamp() - WEEK)

        fields = await self.build(since)

        self.state["last_run"] = today
        self.state["since"] = now.timestamp()
        self.save_state()

        # Not an alert, so it is posted during maintenance too.
        message = await self.notification_service.info(
            title="Weekly summary",
            description=(
                f"Since <t:{int(since)}:D>."
            ),
            fields=fields,
            exempt=True,
            thread_name=f"Weekly summary {today}",
        )

        if self.overflow and message is not None:
            await self._post_full_lists(message, now)

    # (module, heading, method), in the order of the message. A field
    # is only built when its module runs; a method returning None (such
    # as a field turned off in .env) leaves it out too. Routine
    # container updates come last, after the alerts that need attention.
    FIELDS = (
        ("host", "💾 Disks", "_disks"),
        ("torrents", "✅ Torrents completed", "_torrents"),
        ("jellyfin", "📥 Copied from Jellyfin", "_copies"),
        ("jellyfin", "🆕 New in Jellyfin", "_new_in_jellyfin"),
        ("wan", "🌐 Internet", "_outages"),
        ("ups", "🔌 Power", "_power"),
        ("torrents", "🧲 qBittorrent peers", "_no_peers"),
        ("backup", "🗄️ Backup", "_backup"),
        ("jellyfin", "🎞️ Transcoding", "_transcodes"),
        ("jellyfin", "💬 Subtitles", "_subtitles"),
        ("jellyfin", "🍿 Watched this week", "_watched"),
        ("gamevault", "🎮 Played in GameVault", "_played"),
        ("general", "🔔 Alerts", "_alerts"),
        ("containers", "🔄 Container updates", "_container_updates"),
        ("containers", "📦 Images with updates", "_image_updates"),
    )

    async def build(self, since: float) -> list[tuple[str, str, bool]]:
        # Lists too long for their field, posted in a thread afterwards.
        self.overflow: list[tuple[str, list[str]]] = []

        fields = []

        for module, heading, method in self.FIELDS:
            if not modules.enabled(module):
                continue

            value = getattr(self, method)(since)

            if inspect.isawaitable(value):
                value = await value

            if value is not None:
                fields.append((heading, value, False))

        # Discord refuses a field value over 1024 characters.
        return [
            (name, value[:1024], inline)
            for name, value, inline in fields
        ]

    # Changes smaller than this are shown as "unchanged".
    DISK_CHANGE_MIN = 100 * 1024 ** 2

    # Weekly snapshots kept per disk, and how far ahead an estimate is
    # still worth showing.
    FORECAST_POINTS = 5
    FORECAST_MAX_WEEKS = 52

    @classmethod
    def _forecast(cls, points: list, used: int, total: int) -> str | None:
        """
        "full in about 9 weeks", from the average growth over the kept
        weeks (at least two), or None when the disk is not filling up
        or would last longer than FORECAST_MAX_WEEKS.
        """
        if not total or len(points) < 3:
            return None

        (start, first), (end, last) = points[0], points[-1]
        weeks = (end - start) / (7 * 86400)

        if weeks <= 0:
            return None

        growth = (last - first) / weeks

        if growth < cls.DISK_CHANGE_MIN:
            return None

        left = (total - used) / growth

        if left > cls.FORECAST_MAX_WEEKS:
            return None

        if left < 1:
            return "full within a week at this rate"

        if left < 9:
            return f"full in about {round(left)} week{'s' if round(left) != 1 else ''} at this rate"

        return f"full in about {round(left / 4.35)} months at this rate"

    async def _disks(self, since: float | None = None) -> str:
        try:
            current = await FilesystemService().get_used_bytes()
        except Exception as ex:
            logger.warning("[WeeklySummary] Disk usage unavailable: %s", ex)
            return "Not available."

        previous = self.state.get("disks") or {}
        self.state["disks"] = {
            mount: used for mount, (used, _total) in current.items()
        }

        # A few weeks of usage per disk, for the "full in" estimate.
        now = self._now().timestamp()
        history = self.state.get("disk_history") or {}

        for mount, (used, _total) in current.items():
            points = [p for p in history.get(mount, []) if isinstance(p, list) and len(p) == 2]
            points.append([now, used])
            history[mount] = points[-self.FORECAST_POINTS:]

        self.state["disk_history"] = {m: p for m, p in history.items() if m in current}

        lines = []

        for mount, (used, total) in sorted(current.items()):
            line = (
                f"`{mount}` {format_bytes(used)} of {format_bytes(total)} "
                f"({used / total * 100:.0f}%)"
                if total
                else f"`{mount}` {format_bytes(used)}"
            )

            if mount in previous:
                change = used - int(previous[mount])

                # A few KiB or MiB of logs and caches is not news.
                if abs(change) < self.DISK_CHANGE_MIN:
                    line += ", unchanged this week"
                else:
                    sign = "+" if change >= 0 else "−"
                    line += f", {sign}{format_bytes(abs(change))} this week"

            forecast = self._forecast(self.state["disk_history"].get(mount, []), used, total)

            if forecast:
                line += f" · {forecast}"

            lines.append(line)

        if not previous:
            lines.append("Growth is shown from next week on.")

        return "\n".join(lines) or "No filesystems found."

    async def _torrents(self, since: float) -> str:
        service = QBittorrentService()

        try:
            torrents = await service.get_torrents()
        except Exception as ex:
            logger.warning("[WeeklySummary] Torrent list unavailable: %s", ex)
            return "qBittorrent did not answer."
        finally:
            await service.close()

        done = [
            torrent
            for torrent in torrents
            if int(torrent.get("completion_on") or 0) >= since
        ]

        if not done:
            return "None."

        done.sort(key=lambda t: int(t.get("completion_on") or 0))
        size = sum(int(torrent.get("size") or 0) for torrent in done)

        lines = [
            f"• {readable_title(t.get('name'), t.get('category'))} · "
            f"{format_bytes(t.get('size'))}"
            for t in done
        ]

        return self._list_field(
            "✅ Torrents completed",
            f"{len(done)} torrent{'s' if len(done) != 1 else ''}, "
            f"{format_bytes(size)}",
            lines,
        )

    IMAGE_CHECK_TIMEOUT = 120

    @staticmethod
    def image_updates_enabled() -> bool:
        value = os.getenv("WEEKLY_SUMMARY_IMAGE_UPDATES", "true")
        return value.strip().lower() not in {"0", "false", "no", "off"}

    async def _image_updates(self, since: float) -> str | None:
        """
        Running containers whose image has a newer version in its
        registry. None (no field) when turned off or Portainer is not
        set up.
        """
        service = PortainerService()

        if not self.image_updates_enabled() or not service.configured:
            return None

        try:
            found = await asyncio.wait_for(
                image_updates.outdated(service),
                timeout=self.IMAGE_CHECK_TIMEOUT,
            )
        except Exception as ex:
            logger.warning("[WeeklySummary] Image update check failed: %s", ex)
            return "Could not check the registries."

        if not found["checked"]:
            return "No image could be compared with its registry."

        if not found["outdated"]:
            return f"All {found['checked']} images are current."

        lines = [
            f"• `{image}` ({', '.join(names)})"
            for image, names in found["outdated"]
        ]
        text = (
            f"{len(lines)} of {found['checked']} images have a newer version:\n"
            + "\n".join(lines)
        )

        if found["skipped"]:
            text += f"\n({found['skipped']} could not be compared.)"

        return text

    async def _container_updates(self, since: float) -> str:
        try:
            updates = await watchtower_updates.updates_since(since)
        except Exception as ex:
            logger.warning("[WeeklySummary] Watchtower log unavailable: %s", ex)
            return "Could not read Watchtower's log."

        if updates is None:
            return "Not available."

        if not updates:
            return "None."

        lines = []

        for update in updates:
            name = update["name"]

            if update["linked"]:
                name += " (restarted with a linked container)"
            elif update["image"]:
                name += f" ({update['image']})"

            lines.append(f"• {name} · <t:{int(update['time'])}:D>")

        updated = sum(1 for u in updates if not u["linked"])
        linked = len(updates) - updated
        total = f"{updated} container{'s' if updated != 1 else ''} updated"

        if linked:
            total += f", {linked} restarted with them"

        return self._list_field("🔄 Container updates", total, lines)

    def _copies(self, since: float) -> str:
        copies = activity_log.since(since, "jellyfin_copy")

        if not copies:
            return "None."

        files = sum(int(c.get("files") or 0) for c in copies)
        size = sum(int(c.get("bytes") or 0) for c in copies)

        lines = [
            f"• {c.get('title')} · {int(c.get('files') or 0)} file(s), "
            f"{format_bytes(c.get('bytes'))}"
            for c in copies
        ]

        return self._list_field(
            "📥 Copied from Jellyfin",
            f"{len(copies)} request(s), {files} file(s), "
            f"{format_bytes(size)}",
            lines,
        )

    @staticmethod
    def new_content_enabled() -> bool:
        value = os.getenv("WEEKLY_SUMMARY_NEW_CONTENT", "true")
        return value.strip().lower() not in {"0", "false", "no", "off"}

    # One server may take this long, all pages together, before it
    # counts as not answering.
    JELLYFIN_TIMEOUT = 90

    async def _new_in_jellyfin(self, since: float) -> str | None:
        """
        Movies and episodes added to each Jellyfin server this week.
        None (no field) when it is turned off or no server is set up.
        """
        if not self.new_content_enabled():
            return None

        service = JellyfinService()

        if not service.servers:
            return None

        async def added(server):
            try:
                return await asyncio.wait_for(
                    service.list_added_since(server.name, since),
                    timeout=self.JELLYFIN_TIMEOUT,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "[WeeklySummary] %s took too long listing new items.",
                    server.name,
                )
                return None

        try:
            results = await asyncio.gather(
                *(added(server) for server in service.servers)
            )
        finally:
            await service.close()

        # Server names only matter when there is more than one.
        named = len(service.servers) > 1
        totals = []
        silent = []
        lines = []

        for server, items in zip(service.servers, results):
            if items is None:
                silent.append(server.name)
                continue

            movies, series, entries = self._group_added(items)

            if not entries:
                totals.append(f"{server.name}: nothing" if named else "Nothing added.")
                continue

            counts = []

            if movies:
                counts.append(f"{movies} movie{'s' if movies != 1 else ''}")

            if series:
                counts.append(f"{series} series")

            totals.append(
                f"{server.name}: {', '.join(counts)}" if named
                else ", ".join(counts) + "."
            )

            if named:
                lines.append(f"**{server.name}**")

            lines += [f"• {entry}" for entry in entries]

        total = " · ".join(totals)

        if silent:
            total = (total + "\n" if total else "") + "; ".join(
                f"{name} did not answer" for name in silent
            ) + "."

        if not lines:
            return total

        return self._list_field("🆕 New in Jellyfin", total, lines)

    @staticmethod
    def _group_added(items: list[dict]) -> tuple[int, int, list[str]]:
        """
        (movies, series, lines) for one server: movies as "Title (Year)",
        episodes per series and season, "Fallout — Season 2: 3 episodes"
        or "Fallout — S02E03" for a single one.
        """
        movies = []
        seasons: dict[tuple[str, int | None], list[dict]] = {}

        for item in items:
            if item.get("Type") == "Movie":
                name = str(item.get("Name") or "Unknown title")
                year = item.get("ProductionYear")
                movies.append(f"{name} ({year})" if year else name)
            elif item.get("Type") == "Episode":
                series = str(item.get("SeriesName") or "Unknown series")
                season = item.get("ParentIndexNumber")
                season = season if isinstance(season, int) else None
                seasons.setdefault((series, season), []).append(item)

        lines = sorted(set(movies), key=str.casefold)

        for (series, season), episodes in sorted(
            seasons.items(),
            key=lambda pair: (pair[0][0].casefold(), pair[0][1] if pair[0][1] is not None else -1),
        ):
            number = episodes[0].get("IndexNumber")

            if len(episodes) == 1 and season is not None and isinstance(number, int):
                lines.append(f"{series} — S{season:02d}E{number:02d}")
                continue

            count = f"{len(episodes)} episode{'s' if len(episodes) != 1 else ''}"

            if season is None:
                lines.append(f"{series}: {count}")
            elif season == 0:
                lines.append(f"{series} — Specials: {count}")
            else:
                lines.append(f"{series} — Season {season}: {count}")

        return len(set(movies)), len({series for series, _ in seasons}), lines

    # A field value may hold 1024 characters.
    FIELD_LIMIT = 1024

    def _list_field(self, heading: str, total: str, lines: list[str]) -> str:
        """
        The whole list when it fits in the field; otherwise the total,
        with the list kept for a thread under the summary.
        """
        text = total + "\n" + "\n".join(lines)

        if len(text) <= self.FIELD_LIMIT:
            return text

        self.overflow.append((heading, lines))

        return f"{total}\nThe full list is in the thread below."

    # A message may hold 2000 characters.
    MESSAGE_LIMIT = 1900

    async def _post_full_lists(self, message, now: datetime) -> None:
        """
        Post the lists that did not fit in the summary's thread, or in a
        new thread under it when the summary is in the channel itself,
        or below it when the bot may not create threads.
        """
        target = message.channel

        if not isinstance(target, discord.Thread):
            try:
                target = await message.create_thread(
                    name=f"Weekly summary {now.strftime('%Y-%m-%d')}",
                    # Seven days, then Discord archives it; it stays
                    # readable.
                    auto_archive_duration=10080,
                )
            except Exception as ex:
                logger.warning(
                    "[WeeklySummary] Could not create a thread, posting "
                    "the lists in the channel: %s",
                    ex,
                )

        for heading, lines in self.overflow:
            chunk = f"**{heading}**"

            for line in lines:
                if len(chunk) + len(line) + 1 > self.MESSAGE_LIMIT:
                    await target.send(chunk)
                    chunk = ""

                chunk = f"{chunk}\n{line}" if chunk else line

            if chunk:
                await target.send(chunk)

    # Written by scripts/backup.sh, which runs on the server from cron.
    BACKUP_STATUS = DATA_DIR / "backup_status.json"

    @classmethod
    def _backup(cls, since: float) -> str:
        try:
            status = json.loads(cls.BACKUP_STATUS.read_text())
        except FileNotFoundError:
            return "No backup has run yet."
        except Exception as ex:
            logger.warning("[WeeklySummary] Backup status unreadable: %s", ex)
            return "Backup status unreadable."

        when = int(status.get("time") or 0)

        if when < since:
            return f"No backup this week; the last one ran <t:{when}:D>."

        if not status.get("ok"):
            return f"Failed <t:{when}:f>: {status.get('error') or 'unknown error'}"

        where = (
            f"uploaded to {status.get('remote')}"
            if status.get("uploaded")
            else "kept locally only"
        )

        line = f"<t:{when}:f>: {format_bytes(status.get('size'))}, {where}."

        mirrored = int(status.get("mirrored") or 0)

        if mirrored:
            changed = int(status.get("changed") or 0)
            line += (
                f" Mirrored {mirrored} folder{'s' if mirrored != 1 else ''}, "
                f"{changed} file{'s' if changed != 1 else ''} "
                f"{'uploaded' if status.get('uploaded') else 'changed'}."
            )

        return line

    def _subtitles(self, since: float) -> str:
        entries = activity_log.since(since, "subtitles")

        if not entries:
            return "Nothing fetched."

        added = list(dict.fromkeys(
            e.get("title") or "?" for e in entries if e.get("result") == "added"
        ))
        none = sum(1 for e in entries if e.get("result") == "none")
        refused = sum(1 for e in entries if e.get("result") == "refused")

        parts = [f"{len(added)} added"]

        if none:
            parts.append(f"{none} not found")

        if refused:
            parts.append(f"{refused} refused (daily limit)")

        total = ", ".join(parts) + "."

        if not added:
            return total

        # Like the torrent list: everything, in the thread when too long.
        return self._list_field(
            "💬 Subtitles added",
            total,
            [f"• {title}" for title in added],
        )

    async def _played(self, since: float) -> str | None:
        if not play_stats.enabled() or not play_stats.GameVaultService().configured:
            return None

        try:
            text, totals = await play_stats.field(self.state.get("play_minutes"))
        except Exception as ex:
            logger.warning("[WeeklySummary] Play statistics unavailable: %s", ex)
            return "Not available."

        # Kept for the next summary, which shows the difference.
        self.state["play_minutes"] = totals

        return text

    @staticmethod
    async def _watched(since: float) -> str | None:
        try:
            return await watch_stats.field(since)
        except Exception as ex:
            logger.warning("[WeeklySummary] Watch statistics unavailable: %s", ex)
            return "Not available."

    @staticmethod
    def _restart_counts(entries: list[dict]) -> str:
        """"newt restarted 2×; other failed 1×", per container."""
        counts = {}

        for entry in entries:
            name = entry.get("container") or "?"
            ok, failed = counts.get(name, (0, 0))
            counts[name] = (ok + 1, failed) if entry.get("ok") else (ok, failed + 1)

        parts = []

        for name, (ok, failed) in counts.items():
            done = [f"restarted {ok}×"] if ok else []
            done += [f"failed {failed}×"] if failed else []
            parts.append(f"{name} " + ", ".join(done))

        return "; ".join(parts)

    @staticmethod
    def _ranked(values, limit: int = 3) -> str:
        """"Living Room TV ×2, Phone ×1", most frequent first."""
        counts: dict[str, int] = {}

        for value in values:
            counts[value] = counts.get(value, 0) + 1

        top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))

        return ", ".join(f"{name} ×{count}" for name, count in top[:limit])

    @staticmethod
    def _transcodes(since: float) -> str | None:
        """Playback that made Jellyfin transcode (TranscodeMonitor alerts)."""
        entries = activity_log.since(since, "transcode")

        if not entries:
            return None

        ranked = WeeklySummaryMonitor._ranked
        video = [e for e in entries if e.get("what") != "audio"]
        line = (
            f"{len(entries)} transcode{'s' if len(entries) != 1 else ''}"
            + (f" ({len(video)} video)" if len(video) != len(entries) else "")
            + ". Devices: "
            + ranked(e.get("device") or "unknown" for e in entries)
            + "."
        )
        reasons = [r for e in entries for r in e.get("reasons") or []]

        if reasons:
            line += " Reasons: " + ranked(reasons) + "."

        return line

    @staticmethod
    def _power(since: float) -> str | None:
        """Power outages the UPS monitor saw; no field in a quiet week."""
        outages = activity_log.since(since, "power_outage")

        if not outages:
            return None

        durations = [int(o.get("seconds") or 0) for o in outages]

        return (
            f"{len(outages)} outage{'s' if len(outages) != 1 else ''}, "
            f"{format_compact_duration(sum(durations))} on battery in total, "
            f"longest {format_compact_duration(max(durations))}."
        )

    @staticmethod
    def _no_peers(since: float) -> str | None:
        """Restarts made because qBittorrent had no peers (NoPeersMonitor)."""
        restarts = activity_log.since(since, "no_peers_restart")

        if not restarts:
            return None

        return (
            WeeklySummaryMonitor._restart_counts(restarts)
            + " after it lost all its peers."
        )

    @staticmethod
    def _outages(since: float) -> str:
        outages = activity_log.since(since, "wan_outage")
        restarts = activity_log.since(since, "wan_restart")

        if outages:
            durations = [int(o.get("seconds") or 0) for o in outages]
            line = (
                f"{len(outages)} outage{'s' if len(outages) != 1 else ''}, "
                f"{format_compact_duration(sum(durations))} in total, "
                f"longest {format_compact_duration(max(durations))}."
            )
        else:
            line = "No outages."

        # Restarts after outages (WAN_RECOVERY_RESTART), per container.
        if restarts:
            line += "\nAfter outages: " + WeeklySummaryMonitor._restart_counts(restarts) + "."

        return line

    @staticmethod
    def _alerts(since: float) -> str:
        alerts = activity_log.since(since, "alert")
        counts = {}

        for alert in alerts:
            level = alert.get("level") or "info"
            counts[level] = counts.get(level, 0) + 1

        problems = counts.get("critical", 0) + counts.get("warning", 0)

        if not problems:
            return "No warnings or critical alerts."

        parts = [
            f"{counts[level]} {level}"
            for level in ("critical", "warning", "recovered")
            if counts.get(level)
        ]

        # The same alert repeating (a temperature hovering around its
        # threshold) is listed once with a count, most recent first.
        counts_by_title: dict[str, int] = {}

        for alert in alerts:
            if alert.get("level") in {"critical", "warning"}:
                title = str(alert.get("title"))[:40]
                counts_by_title[title] = counts_by_title.get(title, 0) + 1

        latest = list(dict.fromkeys(
            str(a.get("title"))[:40]
            for a in reversed(alerts)
            if a.get("level") in {"critical", "warning"}
        ))[:5]
        recent = ", ".join(
            f"{title} ×{counts_by_title[title]}" if counts_by_title[title] > 1 else title
            for title in latest
        )

        return f"{', '.join(parts)}. Latest: {recent}"
