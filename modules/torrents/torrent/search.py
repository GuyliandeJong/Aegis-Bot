"""Jackett-backed torrent search command implementation."""

import asyncio
import json
import math
import re

from config.paths import user_file

import discord

from modules.jellyfin.jellyfin_download import (
    JellyfinSourceView,
    existing_series_folder,
    expire_view,
    find_missing_content,
)
from modules.torrents import music_release, watchlist
from modules.torrents.torrent.watchlist import WatchlistAddView
from modules.torrents.jackett_service import JackettService
from modules.torrents.qbittorrent_service import QBittorrentService
from modules.jellyfin.jellyfin_compare import (
    compare_copies,
    describe_missing,
    describe_quality,
)
from modules.jellyfin.jellyfin_service import JellyfinService
from modules.torrents import pc_library
from modules.torrents.share_link_service import (
    ShareLinkError,
    ShareLinkService,
)
from utils.formatting import format_bytes
from utils.logger import logger
from utils.open_messages import ExpiringView


class Ranked(list):
    """
    Ranked results, with how many releases were left out as cam or
    telesync recordings. Still a plain list for everything that reads it.
    """

    hidden = 0

    # Releases left out because they are listed under another category.
    other = 0

    # Releases left out of a Movies or Series search as DCP rips.
    dcp = 0

    # Releases left out of a Music search because they are not lossless.
    not_lossless = 0

    # The same releases, scored and ranked, for the button that shows
    # them when the lossless ones are few or none.
    not_lossless_results = ()

    # The search without its edition words that was run as well (PC).
    also_searched = None


class TorrentSearchSelect(discord.ui.Select):
    """Dropdown used to choose a Jackett search result."""

    def __init__(self, search_view):
        self.search_view = search_view

        options = []

        for index, result in enumerate(
            search_view.results,
            start=1,
        ):
            label = search_view.torrent_cog._truncate_name(
                f"{index}. {result['title']}",
                95,
            )

            uploader = result.get("uploader")
            description = (
                ("✓ in qBittorrent · " if str(result.get("info_hash") or "").lower() in getattr(search_view, "have", ()) else "")
                + f"{search_view.torrent_cog._source_name(result['indexer'])} · "
                f"score {result['score']} · "
                f"{result['seeders']} seeders"
                + (
                    f" · {'⭐ ' if result.get('trusted') else ''}{uploader}"
                    if uploader
                    else ""
                )
            )

            options.append(
                discord.SelectOption(
                    label=label,
                    value=str(index - 1),
                    description=description[:100],
                )
            )

        super().__init__(
            placeholder="Choose a torrent to add…",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        await self.search_view.choose_result(
            interaction,
            int(self.values[0]),
        )


class TorrentSearchWatchButton(discord.ui.Button):
    """Watch the title until a release that is not in this list turns up."""

    def __init__(self, search_view):
        self.search_view = search_view

        super().__init__(
            label="Watch for a better release",
            style=discord.ButtonStyle.secondary,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        view = self.search_view

        added, reason = watchlist.add(
            view.query,
            view.category,
            interaction.user.id,
            getattr(interaction.channel, "id", 0),
            seen=[watchlist.result_key(r) for r in view.results],
        )

        if added:
            logger.info(
                "[Watchlist] %s is watching for a better release of "
                "'%s' (%s).",
                interaction.user,
                view.query,
                view.category,
            )
            text = (
                f"**{view.query}** is on your watchlist. The bot checks "
                "twice a day and mentions you when a release turns up "
                "that is not in this list. `/torrent watchlist` shows "
                "your list."
            )
        else:
            text = reason

        await interaction.response.send_message(text, ephemeral=True)


class TorrentSearchBestButton(discord.ui.Button):
    """Add the top release that holds every word of a Music search, without choosing."""

    # Lossless albums are well under this; a bigger release is more likely a collection.
    MAX_BYTES = 4 * music_release.GIB

    def __init__(self, search_view):
        self.search_view = search_view

        super().__init__(
            label="Download best match",
            style=discord.ButtonStyle.primary,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        view = self.search_view
        index = music_release.best_index(
            view.query,
            list(view.results),
            self.MAX_BYTES,
        )

        if index is None:
            await interaction.response.send_message(
                "No release passes the checks: the title must hold every word "
                "of your search, not be a discography, have seeders, state a "
                f"size and be under {format_bytes(self.MAX_BYTES)}. "
                "Choose one from the list.",
                ephemeral=True,
            )
            return

        best = view.results[index]

        # Not the next release down: that would quietly be a worse one.
        if str(best.get("info_hash") or "").lower() in view.have:
            await interaction.response.send_message(
                f"The best match is already in qBittorrent: **{best['title']}**.",
                ephemeral=True,
            )
            return

        logger.info(
            "[TorrentSearch] %s chose the best match for '%s': '%s'.",
            interaction.user,
            view.query,
            view.results[index]["title"],
        )

        await view.choose_result(interaction, index)


class TorrentSearchRevealButton(discord.ui.Button):
    """Show the releases a Music search left out for not being lossless."""

    def __init__(self, search_view, label, callback):
        self.search_view = search_view
        self.reveal = callback

        super().__init__(
            label=label,
            style=discord.ButtonStyle.secondary,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        self.search_view.stop()
        await self.reveal(interaction)


class TorrentSearchCancelButton(discord.ui.Button):
    """Cancel the current torrent search."""

    def __init__(self, search_view):
        self.search_view = search_view

        super().__init__(
            label="Cancel",
            style=discord.ButtonStyle.secondary,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        await self.search_view.cancel(
            interaction
        )


class TorrentJellyfinSearchButton(discord.ui.Button):
    """Continue with the normal Jackett search after a Jellyfin hit."""
    def __init__(self, search_view):
        self.search_view = search_view
        super().__init__(
            label="Search for torrent",
            style=discord.ButtonStyle.primary,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):
        self.search_view.stop()

        # Deferring a button press shows nothing in Discord, and a
        # Jackett search can take a long time. Replace the Jellyfin
        # message straight away so the user can see the search started.
        await interaction.response.edit_message(
            content=None,
            embed=discord.Embed(
                title="Searching for torrents…",
                description=(
                    f"Searching Jackett for "
                    f"**{self.search_view.query}**.\n"
                    "This can take a little while."
                ),
                color=discord.Color.blurple(),
            ),
            view=None,
        )

        await self.search_view.torrent_cog._search(
            interaction,
            query=self.search_view.query,
            category=self.search_view.category,
            skip_jellyfin=True,
        )


class TorrentJellyfinSearchView(ExpiringView):
    """
    Owner-restricted view shown when the title is already in a library:
    Jellyfin for Movies and Series, the PC games folder for PC.
    """
    def __init__(
        self,
        owner_id,
        query,
        category,
        torrent_cog,
    ):
        super().__init__(timeout=180)
        self.owner_id = owner_id
        self.query = query
        self.category = category
        self.torrent_cog = torrent_cog
        self.message = None
        self.add_item(
            TorrentJellyfinSearchButton(self)
        )

    async def on_timeout(self):
        await expire_view(self)

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ):
        if interaction.user.id == self.owner_id:
            return True

        await interaction.response.send_message(
            "Only the person who started this search can use this button.",
            ephemeral=True,
        )
        return False


class TorrentSearchView(ExpiringView):
    """Owner-restricted torrent-search result picker."""

    def __init__(
        self,
        owner_id,
        category,
        results,
        torrent_cog,
        query=None,
        reveal=None,
        have=None,
    ):
        super().__init__(timeout=180)

        # Info hashes already in qBittorrent (a Music search marks them).
        self.have = {str(h).lower() for h in (have or ())}

        self.owner_id = owner_id
        self.category = category
        self.results = results
        self.torrent_cog = torrent_cog
        self.query = query
        self.message = None

        self.add_item(
            TorrentSearchSelect(self)
        )

        # Only when the search text is known: the watchlist searches it.
        if query:
            self.add_item(
                TorrentSearchWatchButton(self)
            )

        # (label, callback): shows what the lossless filter left out.
        if reveal:
            self.add_item(
                TorrentSearchRevealButton(self, *reveal)
            )

        # Music: add the top release that is what was asked for in one click.
        if query and category == "Music":
            self.add_item(
                TorrentSearchBestButton(self)
            )

        self.add_item(
            TorrentSearchCancelButton(self)
        )

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ):
        if interaction.user.id == self.owner_id:
            return True

        await interaction.response.send_message(
            "Only the person who started this search can "
            "control it.",
            ephemeral=True,
        )

        return False

    async def choose_result(
        self,
        interaction,
        result_index,
    ):
        """Resolve and add the selected torrent."""
        result = self.results[result_index]

        logger.info(
            "[TorrentSearch] %s selected '%s' from %s.",
            interaction.user,
            result["title"],
            result["indexer"],
        )

        # Resolving a Jackett download URL can take far longer than the
        # three seconds Discord allows before an interaction expires.
        await interaction.response.defer()

        service = JackettService()

        try:
            magnet = str(
                result.get("magnet") or ""
            ).strip()

            # Normal magnet results need no extra request.
            #
            # Indexers such as 1337x can return an HTTP Jackett
            # download URL. Resolve that URL only now, after
            # the user has actually selected the result.
            if not magnet.lower().startswith("magnet:?"):
                result = await service.resolve_result(
                    result
                )

                magnet = str(
                    result.get("magnet") or ""
                ).strip()

        except Exception as ex:
            logger.exception(
                "[TorrentSearch] Failed to resolve "
                "selected result: %s",
                ex,
            )

            await interaction.followup.send(
                "Unable to resolve the selected torrent. "
                "Please try another result.",
                ephemeral=True,
            )
            return

        finally:
            await service.close()

        if not magnet.lower().startswith("magnet:?"):
            await interaction.followup.send(
                "The selected release could not be resolved "
                "to a usable magnet link. Please try another result.",
                ephemeral=True,
            )
            return

        # TorrentAddMixin owns validation, qBittorrent submission,
        # the live information embed, and its control buttons.
        await self.torrent_cog._add(
            interaction,
            category=self.category,
            magnet=magnet,
        )

    async def cancel(
        self,
        interaction,
    ):
        """Cancel the search and remove its message."""
        logger.info(
            "[TorrentSearch] %s cancelled a torrent search.",
            interaction.user,
        )

        self.stop()

        # After deferring a button press, the "original response" is the
        # message the button is on.
        await interaction.response.defer()

        try:
            await interaction.delete_original_response()
        except discord.NotFound:
            pass
        except discord.HTTPException as ex:
            logger.warning(
                "[TorrentSearch] Could not remove a cancelled search: %s",
                ex,
            )
            await interaction.edit_original_response(
                content="Torrent search cancelled.",
                embed=None,
                view=None,
            )

    async def on_timeout(self):
        """Disable the picker once the interaction expires."""
        for child in self.children:
            child.disabled = True

        if self.message is not None:
            try:
                await self.message.edit(
                    view=self
                )
            except discord.HTTPException:
                pass


class TorrentSearchMixin:
    """Mixin providing scored Jackett searches."""

    # data/torrent_preferences.json when present, otherwise the default
    # in config/.
    PREFERENCES_FILE = user_file("torrent_preferences.json")

    MAX_RESULTS = 25
    DISPLAY_RESULTS = 10

    # Points for a release that names the edition that was searched.
    EDITION_BONUS = 10

    REJECTED_TERMS = {
        "cam",
        "hdcam",
        "hdts",
        "telesync",
        "telecine",
        "tc",
        "ts",
        "camrip",
        "hdcamrip",
        "hdtc",
    }

    # A DCPRip is made from a cinema's digital projection package: a
    # cinema release, not a home release. "DCP.Rip" is two words.
    DCP_TERMS = {
        "dcprip",
        "dcp",
    }

    SEARCH_STOP_WORDS = {
        "a",
        "an",
        "and",
        "in",
        "of",
        "on",
        "the",
        "to",
        "for",
        "with",
    }

    RESOLUTION_PATTERNS = (
        ("2160p", r"\b(?:2160p|4k|uhd)\b"),
        ("1080p", r"\b1080p\b"),
        ("720p", r"\b720p\b"),
    )

    # The Torznab category groups (thousands: 2 movies, 3 audio, 4 PC,
    # 5 TV) each search category may show. 8 ("Other") says nothing, so
    # it is allowed everywhere. Jackett sends no category with a search,
    # so a Movies search also returns games, music and adult releases
    # whose titles match.
    KIND_GROUPS = {
        "Movies": {2, 5, 8},
        "Series": {2, 5, 8},
        "PC": {4, 8},
        "Music": {3, 8},
    }

    @classmethod
    def _kind_groups(cls, result):
        """Category groups (1-8) of a result; custom numbers are ignored."""
        return {
            number // 1000
            for number in result.get("categories") or []
            if isinstance(number, int) and 1000 <= number < 9000
        }

    @classmethod
    def _other_kind(cls, result, category):
        """
        Whether a result is listed only under other kinds of content.

        A result with no category, or only an indexer's own numbers,
        stays: nothing says it is wrong.
        """
        allowed = cls.KIND_GROUPS.get(category)
        groups = cls._kind_groups(result)

        return bool(allowed and groups and not groups & allowed)

    # Words, not substrings: "FLAC24", "24bit-FLAC" and "[FLAC 24-96]"
    # count, "Flacco" does not.
    FLAC_PATTERN = re.compile(r"(?<![a-z])flac(?![a-z])")
    LOSSLESS_PATTERN = re.compile(r"(?<![a-z])lossless(?![a-z])")
    OTHER_LOSSLESS_PATTERN = re.compile(
        r"(?<![a-z])(?:ape|alac|wavpack|wv|wav|tta|tak|dsd)(?![a-z])"
    )
    LOSSY_PATTERN = re.compile(
        r"(?<![a-z])(?:mp3|aac|m4a|ogg|opus|wma)(?![a-z])"
        r"|\b\d{2,3}[\s_]?kbps\b"
    )
    # 24-bit or hi-res markers ("24bit", "[24-96]", "24/48", "Hi-Res"):
    # lossless audio even when no codec is named. A lossy word beats it.
    HI_RES_PATTERN = re.compile(
        r"\b24[\s_-]?bit\b"
        r"|\b24[\s/_-](?:44|48|88|96|176|192)\b"
        r"|(?<![a-z])hi[\s_-]?res(?![a-z])"
    )

    # 16-bit (CD quality) markers: "16bit", "[16-44]", "16/44.1".
    CD_QUALITY_PATTERN = re.compile(
        r"\b16[\s_-]?bit\b"
        r"|\b16[\s/_-](?:44|48)(?:[.,]1)?\b"
    )

    # A whole body of work in one release: the word, in English or
    # Russian, or a span of years ("1983-2016").
    DISCOGRAPHY_PATTERN = re.compile(r"discograph|дискографи")
    YEAR_SPAN_PATTERN = re.compile(
        r"(?<!\d)((?:19|20)\d{2})\s*[-\u2013\u2014]\s*((?:19|20)\d{2})(?!\d)"
    )
    YEAR_SPAN_MIN = 3

    # Scores of a Music search when the preferences do not list them
    # (a copy in data/ replaces the shipped file as a whole).
    DEFAULT_BIT_DEPTH_SCORES = {"24-bit": 10, "16-bit": 0}
    DEFAULT_DISCOGRAPHY_SCORE = -25

    # Torznab categories: Audio/MP3 and Audio/Lossless.
    AUDIO_MP3 = 3010
    AUDIO_LOSSLESS = 3040

    # RuTracker's Hi-Res forums. Jackett files them under plain Audio
    # (3000, not Audio/Lossless) and adds the forum as a custom category,
    # 100000 plus its number, so a Hi-Res release often says nothing about
    # its format. The numbers are the forums whose name contains "Hi-Res"
    # in Jackett's RuTracker definition (src/Jackett.Common/Indexers/
    # Definitions/RuTracker.cs). Custom numbers differ per indexer, so
    # this only applies to results of rutracker.
    RUTRACKER_HI_RES_FORUMS = frozenset(
        100000 + forum
        for forum in (
            1299, 1396, 1397, 1755, 1757, 1884, 1885, 1890, 1893,
            2302, 2303, 2345, 2346, 2512, 2513,
        )
    )

    @classmethod
    def _audio_format(cls, result):
        """
        "flac", "lossless" (a lossless release that does not say which
        codec), "other lossless" (APE, ALAC, WavPack, WAV...), "lossy"
        or "unknown", from the title and the indexer's category.

        A title that names a lossless format is lossless, even when it
        also mentions MP3 ("Lossless + MP3"). A title that names only a
        lossy format beats the category: indexers file mixed releases
        under Audio/Lossless. 24-bit and hi-res markers, and RuTracker's
        Hi-Res forums, count as lossless when nothing says lossy.
        """
        title = str(result.get("title") or "").lower()
        categories = result.get("categories") or []

        if cls.FLAC_PATTERN.search(title):
            return "flac"

        if cls.OTHER_LOSSLESS_PATTERN.search(title):
            return "other lossless"

        if cls.LOSSLESS_PATTERN.search(title):
            return "lossless"

        if cls.LOSSY_PATTERN.search(title) or (
            cls.AUDIO_MP3 in categories
            and cls.AUDIO_LOSSLESS not in categories
        ):
            return "lossy"

        if cls.HI_RES_PATTERN.search(title):
            return "lossless"

        if (
            result.get("indexer") == "rutracker"
            and cls.RUTRACKER_HI_RES_FORUMS.intersection(categories)
        ):
            return "lossless"

        if cls.AUDIO_LOSSLESS in categories:
            return "lossless"

        return "unknown"

    @classmethod
    def _bit_depth(cls, result):
        """
        "24-bit" or "16-bit" when the release says so, otherwise None.

        The same markers that make a release count as lossless without
        a codec (24-bit and hi-res words, RuTracker's Hi-Res forums)
        mean 24-bit here, so the two never disagree. A bare "24" does
        not count: album titles contain numbers.
        """
        title = str(result.get("title") or "").lower()
        categories = result.get("categories") or []

        if cls.HI_RES_PATTERN.search(title) or (
            result.get("indexer") == "rutracker"
            and cls.RUTRACKER_HI_RES_FORUMS.intersection(categories)
        ):
            return "24-bit"

        if cls.CD_QUALITY_PATTERN.search(title):
            return "16-bit"

        return None

    @classmethod
    def _is_discography(cls, title, query):
        """
        Whether a title is a whole discography rather than one album.
        Not when the search itself asks for one.
        """
        title = str(title or "").lower()

        if cls.DISCOGRAPHY_PATTERN.search(str(query or "").lower()):
            return False

        if cls.DISCOGRAPHY_PATTERN.search(title):
            return True

        return any(
            int(end) - int(start) >= cls.YEAR_SPAN_MIN
            for start, end in cls.YEAR_SPAN_PATTERN.findall(title)
        )

    @classmethod
    def _is_lossless(cls, result):
        """Whether a Music search may offer a result: FLAC or any lossless."""
        return cls._audio_format(result) in {
            "flac",
            "lossless",
            "other lossless",
        }

    @classmethod
    def _is_low_quality(cls, title, query):
        """
        Whether a release is a cam or telesync recording.

        A word of the search itself never counts, so looking for the
        film "Cam" does not hide everything.
        """
        return bool(
            (cls.REJECTED_TERMS & cls._search_tokens(title))
            - cls._search_tokens(query)
        )

    @classmethod
    def _is_dcp_rip(cls, title, query):
        """
        Whether a release is a DCP rip (DCPRip, DCP.Rip, DCP).

        A word of the search itself never counts, as for cam releases.
        """
        return bool(
            (cls.DCP_TERMS & cls._search_tokens(title))
            - cls._search_tokens(query)
        )

    @staticmethod
    def _search_tokens(value):
        """Return normalized words suitable for title matching."""
        return {
            token
            for token in re.findall(
                r"[a-z0-9]+",
                str(value).lower(),
            )
            if len(token) >= 2
        }

    @staticmethod
    def _title_has_term(title_lower, term):
        """
        Check whether a preference term appears in a title as a whole
        word or phrase.

        A plain substring test is not enough: "iso" is also found
        inside "episode".
        """
        term = str(term).strip().lower()

        if not term:
            return False

        return re.search(
            rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])",
            title_lower,
        ) is not None

    @classmethod
    def _query_tokens(cls, value):
        """Return ordered normalized query tokens."""
        return re.findall(
            r"[a-z0-9]+",
            str(value).lower(),
        )

    @classmethod
    def _meaningful_query_tokens(cls, value):
        """Return query tokens excluding common stop words."""
        return [
            token
            for token in cls._query_tokens(value)
            if token not in cls.SEARCH_STOP_WORDS
        ]

    @classmethod
    def _token_matches_title(
        cls,
        query_token,
        title_tokens,
    ):
        """
        Check whether a query token meaningfully matches a title token.

        Exact matches are preferred, but incomplete words can also
        match the beginning of a title word.

        Example:

            bo -> boots
        """
        if query_token in title_tokens:
            return True

        if len(query_token) < 2:
            return False

        return any(
            title_token.startswith(query_token)
            for title_token in title_tokens
        )

    @classmethod
    def _fallback_relevance(
        cls,
        result,
        original_query,
    ):
        """
        Determine how strongly a fallback result matches the
        original user query.

        Returns a value from 0.0 to 1.0.

        Example:

            Puss in bo
            Puss in Boots The Last Wish

        matches:

            puss -> puss
            bo   -> boots

        while:

            Puss in bo
            Puss N Bo

        does not sufficiently match because "in" is missing.
        """
        original_tokens = (
            cls._meaningful_query_tokens(
                original_query
            )
        )

        if not original_tokens:
            return 0.0

        title_tokens = cls._search_tokens(
            result.get("title")
        )

        if not title_tokens:
            return 0.0

        matched = sum(
            1
            for token in original_tokens
            if cls._token_matches_title(
                token,
                title_tokens,
            )
        )

        return matched / len(original_tokens)

    @classmethod
    def _filter_fallback_results(
        cls,
        results,
        original_query,
    ):
        """
        Remove fallback results that are not sufficiently relevant
        to the original user query.

        For multi-word queries we require strong coverage of the
        meaningful query terms.
        """
        if not results:
            return []

        original_tokens = (
            cls._meaningful_query_tokens(
                original_query
            )
        )

        if not original_tokens:
            return []

        minimum_relevance = 1.0

        if len(original_tokens) >= 4:
            minimum_relevance = 0.75

        filtered = []

        for result in results:
            relevance = cls._fallback_relevance(
                result,
                original_query,
            )

            result["_fallback_relevance"] = relevance

            if relevance >= minimum_relevance:
                filtered.append(result)

        return filtered

    @classmethod
    def _search_fallback_queries(cls, query):
        """
        Build conservative fallback queries.

        The original query is handled separately.

        Examples:

            Puss in bo
                -> Puss in

            The Last of Us par
                -> The Last of Us

            Lord of the Rings
                -> Lord of the Rings
                -> Lord Rings
        """
        tokens = cls._query_tokens(query)

        if len(tokens) < 2:
            return []

        candidates = []

        def add_candidate(candidate_tokens):
            if not candidate_tokens:
                return

            candidate = " ".join(
                candidate_tokens
            ).strip()

            if (
                candidate
                and candidate != query.lower()
                and candidate not in candidates
            ):
                candidates.append(candidate)

        # Most conservative fallback:
        #
        # Remove only the final token while preserving everything
        # before it.
        #
        # "Puss in bo" -> "Puss in"
        add_candidate(
            tokens[:-1]
        )

        # Next fallback:
        #
        # Remove common stop words while preserving word order.
        meaningful_tokens = [
            token
            for token in tokens[:-1]
            if token not in cls.SEARCH_STOP_WORDS
        ]

        if meaningful_tokens:
            add_candidate(
                meaningful_tokens
            )

        # Absolute last resort:
        #
        # Search for the first meaningful word.
        #
        # Results are still filtered against the complete original
        # query, so unrelated releases should be rejected.
        if len(meaningful_tokens) >= 2:
            add_candidate(
                meaningful_tokens[:1]
            )

        return candidates

    def _load_preferences(self):
        """Load editable torrent scoring preferences."""
        if not self.PREFERENCES_FILE.exists():
            logger.warning(
                "[TorrentSearch] Preference file is missing: %s",
                self.PREFERENCES_FILE,
            )
            return {}

        try:
            with self.PREFERENCES_FILE.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)

            if isinstance(data, dict):
                return data

            logger.warning(
                "[TorrentSearch] Preference file must contain "
                "a JSON object."
            )

        except Exception as ex:
            logger.error(
                "[TorrentSearch] Failed to load preferences: %s",
                ex,
            )

        return {}

    @classmethod
    def _result_resolution(cls, title):
        """Return the best-known resolution found in a title."""
        title = str(title).lower()

        for resolution, pattern in cls.RESOLUTION_PATTERNS:
            if re.search(
                pattern,
                title,
            ):
                return resolution

        return None

    @classmethod
    def _has_preferred_resolution(
        cls,
        results,
        preferred_resolutions,
    ):
        """Check whether a stronger preferred result exists."""
        preferred = {
            str(value).lower()
            for value in preferred_resolutions
        }

        if not preferred:
            return False

        return any(
            cls._result_resolution(
                result.get("title")
            ) in preferred
            for result in results
        )

    @staticmethod
    def _category_preferences(
        preferences,
        category,
    ):
        """Return the rules for the selected qBittorrent category."""
        categories = preferences.get(
            "categories",
            {},
        )

        if not isinstance(
            categories,
            dict,
        ):
            return {}

        result = categories.get(
            category,
            {},
        )

        return (
            result
            if isinstance(result, dict)
            else {}
        )

    @classmethod
    def _score_result(
        cls,
        result,
        query,
        category_preferences,
        has_preferred_resolution,
    ):
        """Score title relevance, swarm health, and preferences."""
        title = str(
            result.get("title") or ""
        )

        title_lower = title.lower()

        query_tokens = cls._search_tokens(
            query
        )

        title_tokens = cls._search_tokens(
            title
        )

        score = 0
        reasons = []

        matched_tokens = len(
            query_tokens & title_tokens
        )

        if query_tokens:
            coverage = (
                matched_tokens
                / len(query_tokens)
            )

            score += round(
                coverage * 50
            )

            if coverage == 1:
                reasons.append(
                    "title match"
                )
            elif coverage >= 0.6:
                reasons.append(
                    "close title match"
                )
            else:
                reasons.append(
                    "partial title match"
                )

        normalized_query = re.sub(
            r"[^a-z0-9]+",
            "",
            str(query).lower(),
        )

        normalized_title = re.sub(
            r"[^a-z0-9]+",
            "",
            title_lower,
        )

        if (
            normalized_query
            and normalized_query
            in normalized_title
        ):
            score += 20

        seeders = max(
            0,
            int(
                result.get("seeders")
                or 0
            ),
        )

        leechers = max(
            0,
            int(
                result.get("leechers")
                or 0
            ),
        )

        if seeders:
            score += min(
                30,
                round(
                    math.log10(
                        seeders + 1
                    ) * 12
                ),
            )

            reasons.append(
                f"{seeders} seeders"
            )

        if (
            seeders > leechers
            and seeders >= 5
        ):
            score += 5
            reasons.append(
                "healthy swarm"
            )

        rejected = (
            cls.REJECTED_TERMS
            & cls._search_tokens(title)
        ) - query_tokens

        if rejected:
            score -= 75
            reasons.append(
                "low-quality source"
            )

        resolution = cls._result_resolution(
            title
        )

        resolution_scores = (
            category_preferences.get(
                "resolution_scores",
                {},
            )
        )

        fallback_scores = (
            category_preferences.get(
                "fallback_resolution_scores",
                {},
            )
        )

        if resolution:
            resolution_score = int(
                resolution_scores.get(
                    resolution,
                    0,
                )
            )

            if (
                resolution in fallback_scores
                and not has_preferred_resolution
            ):
                resolution_score = int(
                    fallback_scores[
                        resolution
                    ]
                )

                reasons.append(
                    f"{resolution} fallback"
                )

            elif resolution_score:
                if resolution_score > 0:
                    reasons.append(
                        f"{resolution} preferred"
                    )
                else:
                    reasons.append(
                        f"{resolution} lower priority"
                    )

            score += resolution_score

        codec_scores = (
            category_preferences.get(
                "codec_scores",
                {},
            )
        )

        matched_codec_scores = [
            int(codec_score)
            for codec, codec_score
            in codec_scores.items()
            if cls._title_has_term(
                title_lower,
                codec,
            )
        ]

        if matched_codec_scores:
            codec_score = max(
                matched_codec_scores
            )

            score += codec_score

            if codec_score > 0:
                reasons.append(
                    "efficient encode"
                )

        avoid_term_scores = (
            category_preferences.get(
                "avoid_term_scores",
                {},
            )
        )

        matched_avoid_scores = [
            int(term_score)
            for term, term_score
            in avoid_term_scores.items()
            if cls._title_has_term(
                title_lower,
                term,
            )
        ]

        if matched_avoid_scores:
            avoid_score = min(
                matched_avoid_scores
            )

            score += avoid_score

            reasons.append(
                "large source release"
            )

        # Audio format, for categories that score it (Music).
        format_scores = category_preferences.get("format_scores")

        if isinstance(format_scores, dict):
            audio_format = cls._audio_format(result)
            format_score = int(format_scores.get(audio_format, 0))
            score += format_score

            label = {
                "flac": "FLAC",
                "lossless": "lossless",
                "other lossless": "lossless, not FLAC",
                "lossy": "lossy format",
            }.get(audio_format)

            if label and format_score:
                reasons.insert(0, label)

        # Music only (the category that scores audio formats): bit
        # depth among the lossless releases, and whole discographies
        # below single albums.
        if isinstance(format_scores, dict):
            if cls._is_lossless(result):
                depth = cls._bit_depth(result)
                depth_scores = category_preferences.get(
                    "bit_depth_scores",
                    cls.DEFAULT_BIT_DEPTH_SCORES,
                )
                depth_score = (
                    int(depth_scores.get(depth, 0))
                    if depth and isinstance(depth_scores, dict)
                    else 0
                )
                score += depth_score

                if depth and depth_score:
                    reasons.insert(1 if reasons else 0, depth)

            if cls._is_discography(title, query):
                score += int(
                    category_preferences.get(
                        "discography_score",
                        cls.DEFAULT_DISCOGRAPHY_SCORE,
                    )
                )
                reasons.insert(0, "discography")

        size = max(
            0,
            int(
                result.get("size")
                or 0
            ),
        )

        if size == 0:
            score -= 5

        # Your own judgement of uploaders (torrent_preferences.json).
        # Matched on the uploader's name only, not on group names in
        # the title, which anyone can put there.
        uploader = str(result.get("uploader") or "").strip().casefold()
        result["trusted"] = False

        if uploader:
            trusted = {
                str(name).strip().casefold()
                for name in category_preferences.get("trusted_uploaders", [])
            }
            blocked = {
                str(name).strip().casefold()
                for name in category_preferences.get("blocked_uploaders", [])
            }

            if uploader in blocked:
                score += int(category_preferences.get("blocked_uploader_score", -100))
                reasons.insert(0, "blocked uploader")
            elif uploader in trusted:
                score += int(category_preferences.get("trusted_uploader_score", 30))
                reasons.insert(0, "trusted uploader")
                result["trusted"] = True

        result["score"] = score

        result["score_reason"] = (
            ", ".join(
                reasons[:3]
            )
            or "basic match"
        )

        return result

    @staticmethod
    def _source_name(indexer):
        """Turn a Jackett indexer ID into a readable label."""
        names = {
            "rutracker": "RuTracker.org",
            "rutracker-ru": "RuTracker.RU",
            "thepiratebay": "The Pirate Bay",
            "1337x": "1337x",
        }

        return names.get(
            indexer,
            str(indexer).replace(
                "-",
                " ",
            ).title(),
        )

    def _build_search_embed(
        self,
        query,
        category,
        results,
        errors,
    ):
        """Build a Discord-safe search-result embed."""
        embed = discord.Embed(
            title="Torrent Search",
            description=(
                f"Results for **{query}**\n"
                f"Target category: **{category}**\n\n"
                "Choose a release from the dropdown below. "
                "Results are ordered by recommendation score."
            ),
            color=discord.Color.blurple(),
        )

        for position, result in enumerate(
            results[
                :self.DISPLAY_RESULTS
            ],
            start=1,
        ):
            title = self._truncate_name(
                result["title"],
                210,
            )

            source = self._source_name(
                result["indexer"]
            )

            embed.add_field(
                name=f"{position}. {title}",
                value=(
                    f"`Score {result['score']}` · "
                    f"{source}"
                    + (
                        f" · {'⭐ ' if result.get('trusted') else 'by '}"
                        f"{discord.utils.escape_markdown(result['uploader'])}"
                        if result.get("uploader")
                        else ""
                    )
                    + "\n"
                    f"🌱 {result['seeders']} seeders · "
                    f"📦 {self._format_bytes(result['size'])}\n"
                    f"_{result['score_reason']}_"
                ),
                inline=False,
            )

        source_names = sorted(
            {
                self._source_name(
                    result["indexer"]
                )
                for result in results
            }
        )

        footer = (
            f"{len(results)} ranked result(s) · "
            f"Sources: {', '.join(source_names)}"
        )

        if getattr(results, "also_searched", None):
            footer += f" · also searched “{results.also_searched}”"

        hidden = [
            (getattr(results, "hidden", 0), "cam"),
            (getattr(results, "other", 0), "other categories"),
            (getattr(results, "not_lossless", 0), "not lossless"),
        ]
        total = sum(count for count, _ in hidden)

        if total:
            reasons = ", ".join(label for count, label in hidden if count)
            footer += f" · {total} hidden ({reasons})"

        embed.set_footer(text=footer)

        if errors:
            unavailable = ", ".join(
                self._source_name(indexer)
                for indexer in errors
            )

            embed.add_field(
                name="Unavailable source",
                value=unavailable,
                inline=False,
            )

        return embed

    # "Digital Deluxe Edition", "Game of the Year Edition", "GOTY": words
    # a release title often leaves out, though it is the same game.
    EDITION_WORDS = re.compile(pc_library.EDITION.pattern, re.IGNORECASE)

    @classmethod
    def _core_query(cls, query, category):
        """
        The PC search without its edition words ("Phantom Blade Zero -
        Digital Deluxe Edition" -> "Phantom Blade Zero"), or None when
        there is nothing to leave out or the category is not PC.

        Releases of the same game often do not repeat the edition in
        their title, so a search with it would miss them.
        """
        if category != "PC":
            return None

        core = cls.EDITION_WORDS.sub(" ", str(query or ""))
        core = re.sub(r"\s+", " ", core).strip(" \t-\u2013\u2014:")

        if not core or core.lower() == str(query).strip().lower():
            return None

        # "The Complete Edition" would leave "The": nothing to search for.
        if not cls._search_tokens(core) - cls.SEARCH_STOP_WORDS:
            return None

        return core

    @staticmethod
    def _merge_results(first, second):
        """Both lists, the first one's copy kept when a release is in both."""
        merged = list(first)
        seen = {watchlist.result_key(result) for result in merged}

        for result in second:
            key = watchlist.result_key(result)

            if key not in seen:
                seen.add(key)
                merged.append(result)

        return merged

    async def _run_search(
        self,
        service,
        query,
    ):
        """Run one Jackett search."""
        return await service.search(
            query
        )

    async def _check_jellyfin(
        self,
        query,
        category,
    ):
        """
        Check configured Jellyfin servers before torrent searching.
        A Jellyfin failure is non-fatal and never prevents Jackett
        from being searched.
        """
        if category not in {"Movies", "Series", "Music"}:
            return []

        service = JellyfinService()

        if not service.servers:
            await service.close()
            return []

        try:
            return await service.find_matches(
                query,
                category,
            )

        except Exception as ex:
            logger.exception(
                "[TorrentSearch] Jellyfin availability check failed: %s",
                ex,
            )
            return []

        finally:
            await service.close()

    @staticmethod
    def _build_pc_library_embed(names):
        """The "already in the PC games folder" embed. Names only."""
        shown = names[:10]
        lines = [f"• {discord.utils.escape_markdown(name)}" for name in shown]

        if len(names) > len(shown):
            lines.append(f"…and {len(names) - len(shown)} more")

        return discord.Embed(
            title="Already in your PC games folder",
            description=(
                "\n".join(lines)
                + "\n\nNo torrent search has been performed."
            ),
            color=discord.Color.green(),
        )

    @staticmethod
    def _jellyfin_download_source(matches, category):
        """
        Return the match a title can be downloaded from, if any.

        A download is only offered when the primary library does not
        have the title, another server does, and a library folder is
        configured for the category.
        """
        if any(match.get("primary") for match in matches):
            return None

        if JellyfinService.library_dir(category) is None:
            return None

        for match in matches:
            if match.get("item_id"):
                return match

        return None

    @staticmethod
    def _build_jellyfin_embed(
        matches,
        download_source=None,
        missing=None,
        comparison=None,
    ):
        """
        Build the "already available" embed.

        Each Jellyfin server that has the title is listed by name, so
        the user can see whose library it is in, with the quality of
        its copy for movies.
        """
        lines = []

        for match in matches:
            title = str(
                match.get("title")
                or "Unknown title"
            )

            year = match.get("year")

            if year:
                title = f"{title} ({year})"

            server_url = str(
                match.get("url")
                or ""
            ).strip()

            line = f"**{match.get('server')}** — {title}"

            if server_url:
                line += f"\n`{server_url}`"

            quality = describe_quality(
                match.get("quality"),
                format_bytes,
            )

            if quality and match.get("type") == "Movie":
                score = (comparison or {}).get("scores", {}).get(
                    str(match.get("server"))
                )

                if score is not None:
                    quality += f" · score {score}"

                line += f"\n{quality}"

            subtitles = JellyfinService.describe_subtitles(
                match.get("subtitles")
            )

            if subtitles:
                line += f"\n{subtitles}"

            lines.append(line)

        if len(matches) == 1:
            title = (
                f"Already available on {matches[0].get('server')}"
            )
        else:
            title = (
                f"Already available on {len(matches)} Jellyfin servers"
            )

        if missing:
            server = download_source.get("server")

            if all(entry["complete"] for entry in missing):
                title = f"{server} has more seasons"
            else:
                title = f"{server} has more episodes"

            closing = (
                f"Your library is missing: "
                f"**{describe_missing(missing)}**.\n"
                f"You can copy them from {server} or search for "
                "a torrent instead."
            )

        elif download_source is not None:
            title = f"Available on {download_source.get('server')}"
            closing = (
                "It is not in your own library yet. You can copy it "
                f"from {download_source.get('server')} or search for "
                "a torrent instead."
            )
        else:
            closing = "No torrent search has been performed."

        verdict = (comparison or {}).get("verdict")

        if verdict:
            closing = f"{verdict}\n\n{closing}"

        return discord.Embed(
            title=title,
            description=(
                "\n\n".join(lines)
                + f"\n\n{closing}"
            ),
            color=discord.Color.green(),
        )

    async def _find_torrents(
        self,
        query,
        category,
        broaden=True,
    ):
        """
        Search Jackett and rank the results by the preferences.

        Tries the exact query first and broadens it only when that
        finds nothing (never with broaden=False: the music discovery
        needs every word of the artist and album in a title, which a
        broader query cannot give, and each search takes a while).
        Returns (ranked results, errors per indexer,
        the query that was searched, whether it was broadened).
        Raises when Jackett cannot be searched at all.

        Music offers lossless releases (FLAC first) and nothing else,
        unless `lossless_only` under Music in the preferences is false.
        """
        service = JackettService()

        # PC: the same search without the edition words, run next to the
        # exact one, so a release that leaves the edition out is found.
        core = self._core_query(query, category)
        also_searched = None

        try:
            # Always try the exact user query first.
            if core:
                exact, extra = await asyncio.gather(
                    self._run_search(service, query),
                    self._run_search(service, core),
                    return_exceptions=True,
                )

                if isinstance(exact, Exception):
                    raise exact

                results, errors = exact

                if isinstance(extra, Exception):
                    logger.warning(
                        "[TorrentSearch] The search for '%s' failed: %s",
                        core,
                        extra,
                    )
                else:
                    extra_results, extra_errors = extra
                    results = self._merge_results(results, extra_results)
                    errors = {**extra_errors, **errors}
                    also_searched = core
            else:
                results, errors = (
                    await self._run_search(
                        service,
                        query,
                    )
                )

            searched_query = query
            fallback_used = False

            # Only broaden the search if the exact query returned
            # absolutely nothing.
            if not results and broaden:
                fallback_queries = (
                    self._search_fallback_queries(
                        query
                    )
                )

                for fallback_query in fallback_queries:
                    logger.info(
                        "[TorrentSearch] No results for '%s'. "
                        "Trying fallback query '%s'.",
                        query,
                        fallback_query,
                    )

                    (
                        fallback_results,
                        fallback_errors,
                    ) = await self._run_search(
                        service,
                        fallback_query,
                    )

                    errors.update(
                        fallback_errors
                    )

                    if not fallback_results:
                        continue

                    # A fallback query may return results that are
                    # technically valid to Jackett but unrelated to
                    # what the user typed. Filter them against the
                    # original query before accepting them.
                    relevant_results = (
                        self._filter_fallback_results(
                            fallback_results,
                            query,
                        )
                    )

                    if not relevant_results:
                        logger.info(
                            "[TorrentSearch] Fallback query "
                            "'%s' returned results, but none "
                            "were sufficiently relevant to '%s'.",
                            fallback_query,
                            query,
                        )
                        continue

                    results = relevant_results
                    searched_query = fallback_query
                    fallback_used = True

                    logger.info(
                        "[TorrentSearch] Fallback query "
                        "'%s' returned %d relevant result(s).",
                        fallback_query,
                        len(results),
                    )

                    break

        finally:
            await service.close()

        preferences = self._load_preferences()

        category_preferences = (
            self._category_preferences(
                preferences,
                category,
            )
        )

        # Cam and telesync releases are never offered for movies. The
        # count is kept, so the search can say why nothing is left.
        hidden = 0

        if category_preferences.get(
            "reject_low_quality",
            category == "Movies",
        ):
            kept = [
                result
                for result in results
                if not self._is_low_quality(
                    result.get("title"),
                    query,
                )
            ]
            hidden = len(results) - len(kept)
            results = kept

            if hidden:
                logger.info(
                    "[TorrentSearch] Hid %d cam or telesync "
                    "release(s) for '%s'.",
                    hidden,
                    query,
                )

        # DCP rips are never offered for films or series either.
        dcp = 0

        if category_preferences.get(
            "reject_dcp_rips",
            category in ("Movies", "Series"),
        ):
            kept = [
                result
                for result in results
                if not self._is_dcp_rip(
                    result.get("title"),
                    query,
                )
            ]
            dcp = len(results) - len(kept)
            results = kept

            if dcp:
                logger.info(
                    "[TorrentSearch] Hid %d DCP rip(s) for '%s'.",
                    dcp,
                    query,
                )

        # Releases listed under another kind of content (games and
        # music in a Movies search, adult releases anywhere) are left
        # out too.
        other = 0

        if category_preferences.get(
            "hide_other_kinds",
            category in self.KIND_GROUPS,
        ):
            kept = [
                result
                for result in results
                if not self._other_kind(result, category)
            ]
            other = len(results) - len(kept)

            if other:
                seen_groups = sorted(
                    f"{group}xxx"
                    for result in results
                    if self._other_kind(result, category)
                    for group in self._kind_groups(result)
                )
                logger.info(
                    "[TorrentSearch] Hid %d %s result(s) for '%s' listed "
                    "under other categories: %s.",
                    other,
                    category,
                    query,
                    ", ".join(seen_groups),
                )

            results = kept

        # Music is lossless-only: everything not shown to be lossless
        # goes, including releases that say nothing about their format.
        not_lossless = 0
        not_lossless_list = []

        if category == "Music" and category_preferences.get(
            "lossless_only",
            True,
        ):
            kept = [
                result
                for result in results
                if self._is_lossless(result)
            ]
            not_lossless_list = [
                result
                for result in results
                if not self._is_lossless(result)
            ]
            not_lossless = len(results) - len(kept)
            results = kept

            if not_lossless:
                logger.info(
                    "[TorrentSearch] Hid %d release(s) that are not "
                    "lossless for '%s'.",
                    not_lossless,
                    query,
                )

        has_preferred_resolution = (
            self._has_preferred_resolution(
                results,
                category_preferences.get(
                    "preferred_resolutions",
                    [],
                ),
            )
        )

        # Uploader lists only count for the categories in
        # uploader_categories (default PC: software you run yourself).
        # The uploader's name is shown everywhere.
        uploader_categories = preferences.get("uploader_categories", ["PC"])
        applies = category in uploader_categories

        category_preferences = {
            **category_preferences,
            "trusted_uploaders": preferences.get("trusted_uploaders", []) if applies else [],
            "blocked_uploaders": preferences.get("blocked_uploaders", []) if applies else [],
            "trusted_uploader_score": preferences.get("trusted_uploader_score", 30),
            "blocked_uploader_score": preferences.get("blocked_uploader_score", -100),
        }

        # Relevance is judged on the game's name; the edition words only
        # give a release that has them a small lead.
        score_query = core or query
        edition = (
            self._search_tokens(query) - self._search_tokens(core)
            if core
            else set()
        )

        ranked_results = [
            self._score_result(
                result,
                score_query,
                category_preferences,
                has_preferred_resolution,
            )
            for result in results
        ]

        if edition:
            for result in ranked_results:
                if edition <= self._search_tokens(result.get("title") or ""):
                    result["score"] += self.EDITION_BONUS
                    result["score_reason"] = ", ".join(
                        ["edition match", *result["score_reason"].split(", ")][:3]
                    )

        ranked_results.sort(
            key=lambda result: (
                result["score"],
                result["seeders"],
                result["grabs"],
            ),
            reverse=True,
        )

        # What the lossless filter left out, ranked the same way, for
        # the button that shows it.
        hidden_ranked = [
            self._score_result(
                result,
                query,
                category_preferences,
                has_preferred_resolution,
            )
            for result in not_lossless_list
        ]
        hidden_ranked.sort(
            key=lambda result: (
                result["score"],
                result["seeders"],
                result["grabs"],
            ),
            reverse=True,
        )

        ranked_results = Ranked(
            ranked_results[
                :self.MAX_RESULTS
            ]
        )
        ranked_results.hidden = hidden
        ranked_results.dcp = dcp
        ranked_results.other = other
        ranked_results.also_searched = also_searched
        ranked_results.not_lossless = not_lossless
        ranked_results.not_lossless_results = tuple(
            hidden_ranked[:self.MAX_RESULTS]
        )

        return (
            ranked_results,
            errors,
            searched_query,
            fallback_used,
        )

    async def _reveal_not_lossless(
        self,
        interaction,
        query,
        category,
        results,
        errors,
    ):
        """
        Replace the message with the results of a Music search including
        the releases that are not lossless, ranked together: the
        lossless ones keep their lead through their format score.
        """
        merged = Ranked(
            sorted(
                list(results) + list(results.not_lossless_results),
                key=lambda result: (
                    result["score"],
                    result["seeders"],
                    result["grabs"],
                ),
                reverse=True,
            )[:self.MAX_RESULTS]
        )
        merged.hidden = getattr(results, "hidden", 0)
        merged.dcp = getattr(results, "dcp", 0)
        merged.other = getattr(results, "other", 0)

        embed = self._build_search_embed(
            query,
            category,
            merged,
            errors,
        )
        embed.description = (
            "**Releases that are not lossless are shown too.**\n\n"
            + (embed.description or "")
        )

        view = TorrentSearchView(
            owner_id=interaction.user.id,
            category=category,
            results=merged,
            torrent_cog=self,
            query=query,
            have=await self._music_have(category),
        )

        logger.info(
            "[TorrentSearch] %s asked for the %d release(s) that are "
            "not lossless for '%s'.",
            interaction.user,
            len(results.not_lossless_results),
            query,
        )

        await interaction.response.edit_message(
            content=None,
            embed=embed,
            view=view,
        )

        view.message = interaction.message

    @staticmethod
    async def _music_have(category):
        """Info hashes already in qBittorrent, for a Music search; empty when it cannot be asked."""
        if category != "Music":
            return set()

        service = QBittorrentService()

        try:
            return {str(t.get("hash", "")).lower() for t in await service.get_torrents()}
        except Exception as ex:
            logger.warning(
                "[TorrentSearch] qBittorrent's list is not available: %s", type(ex).__name__,
            )
            return set()
        finally:
            await service.close()

    @staticmethod
    def _reveal_label(results=None, the=True):
        """The button text: short, the numbers are in the message."""
        return "Show hidden"

    def _reveal_button(self, query, category, results, errors, label):
        """(label, callback) for a view, or None when nothing is hidden."""
        if category != "Music" or not getattr(results, "not_lossless_results", ()):
            return None

        async def reveal(interaction):
            await self._reveal_not_lossless(
                interaction,
                query,
                category,
                results,
                errors,
            )

        return (label, reveal)

    async def _search(
        self,
        interaction,
        query,
        category,
        skip_jellyfin=False,
        note=None,
    ):
        """
        Search Jellyfin first, then Jackett if necessary.

        `note` is shown above the results (and above the "nothing found"
        text); the GameVault update buttons use it to say which version
        you already have.
        """
        prefix = f"{note}\n\n" if note else ""

        query = str(
            query or ""
        ).strip()

        if not query:
            await interaction.response.send_message(
                "Please provide something to search for.",
                ephemeral=True,
            )
            return

        if not interaction.response.is_done():
            await interaction.response.defer()

        # A Google share link can be pasted instead of a title. It is
        # turned into "Title Year", and tells movies from series.
        if ShareLinkService.is_link(query):
            try:
                resolved = await ShareLinkService().resolve(query)

            except ShareLinkError as ex:
                await interaction.edit_original_response(
                    content=str(ex),
                    embed=None,
                    view=None,
                )
                return

            query = resolved["title"]

            if (
                resolved["kind"]
                and category in {"Movies", "Series"}
                and resolved["kind"] != category
            ):
                logger.info(
                    "[TorrentSearch] '%s' is in %s, not %s; "
                    "searching that category instead.",
                    query,
                    resolved["kind"],
                    category,
                )

                category = resolved["kind"]

            # Movie releases carry their year, so adding it narrows
            # the search. Series releases are named by season instead,
            # and a year would hide most of them.
            if (
                category == "Movies"
                and resolved["year"]
                and str(resolved["year"]) not in query
            ):
                query = f"{query} {resolved['year']}"

        # PC games: look in the games folder (PC_GAMES_DIR), when there
        # is one. The "Search for torrent" button comes back here with
        # skip_jellyfin set, so it is not checked twice.
        if category == "PC" and not skip_jellyfin:
            owned = await pc_library.find(query)

            if owned:
                logger.info(
                    "[TorrentSearch] '%s' is already in the PC games "
                    "folder. Skipping torrent search.",
                    query,
                )

                view = TorrentJellyfinSearchView(
                    owner_id=interaction.user.id,
                    query=query,
                    category=category,
                    torrent_cog=self,
                )

                view.message = await interaction.edit_original_response(
                    content=None,
                    embed=self._build_pc_library_embed(owned),
                    view=view,
                )
                return

        # Check Jellyfin before creating or querying Jackett.
        #
        # Movies, Series and Music are checked. A Music search only
        # stops at an album when the text names the artist and the album.
        jellyfin_matches = []
        if not skip_jellyfin:
            jellyfin_matches = await self._check_jellyfin(
                query,
                category,
            )

        if jellyfin_matches:
            logger.info(
                "[TorrentSearch] '%s' is already available on %s. "
                "Skipping torrent search.",
                query,
                ", ".join(
                    str(match.get("server"))
                    for match in jellyfin_matches
                ),
            )

            download_source = self._jellyfin_download_source(
                jellyfin_matches,
                category,
            )

            # The primary library may have the series but lack seasons
            # or episodes that another server has.
            missing = None
            own_episodes = None
            folder_name = None

            if download_source is None:
                try:
                    found = await find_missing_content(
                        jellyfin_matches,
                        category,
                    )
                except Exception as ex:
                    logger.exception(
                        "[TorrentSearch] Episode comparison failed: %s",
                        ex,
                    )
                    found = None

                if found is not None:
                    download_source = found["source"]
                    missing = found["missing"]
                    own_episodes = found["own_episodes"]

                    folder_name = existing_series_folder(
                        found["primary"],
                        JellyfinService.library_dir(category),
                    )

            # Score each server's copy and say which fits the torrent
            # preferences best, for movies; series episodes differ too
            # much from file to file to compare.
            comparison = None

            if category == "Movies":
                comparison = compare_copies(
                    jellyfin_matches,
                    self._category_preferences(
                        self._load_preferences(),
                        category,
                    ),
                )

            if download_source is not None:
                view = JellyfinSourceView(
                    owner_id=interaction.user.id,
                    query=query,
                    category=category,
                    torrent_cog=self,
                    match=download_source,
                    missing=missing,
                    own_episodes=own_episodes,
                    folder_name=folder_name,
                )
            else:
                view = TorrentJellyfinSearchView(
                    owner_id=interaction.user.id,
                    query=query,
                    category=category,
                    torrent_cog=self,
                )

            # Kept so the view can grey out its buttons when it expires.
            view.message = await interaction.edit_original_response(
                content=None,
                embed=self._build_jellyfin_embed(
                    jellyfin_matches,
                    download_source,
                    missing,
                    comparison,
                ),
                view=view,
            )
            return

        try:
            (
                ranked_results,
                errors,
                searched_query,
                fallback_used,
            ) = await self._find_torrents(
                query,
                category,
            )

        except Exception as ex:
            logger.exception(
                "[TorrentSearch] Jackett search failed: %s",
                ex,
            )

            await interaction.edit_original_response(
                content=(
                    "Unable to search Jackett. Check the bot logs "
                    "and the Jackett connection settings."
                ),
                embed=None,
                view=None,
            )
            return

        if not ranked_results:
            detail = ""

            if errors:
                detail = (
                    "\nJackett could not query: "
                    + ", ".join(
                        self._source_name(
                            indexer
                        )
                        for indexer in errors
                    )
                )

            hidden = getattr(ranked_results, "hidden", 0)
            other = getattr(ranked_results, "other", 0)
            dcp = getattr(ranked_results, "dcp", 0)
            not_lossless = getattr(ranked_results, "not_lossless", 0)

            view = WatchlistAddView(
                interaction.user.id,
                query,
                category,
                hidden=hidden + other + dcp + not_lossless,
                reveal=self._reveal_button(
                    query,
                    category,
                    ranked_results,
                    errors,
                    self._reveal_label(ranked_results),
                ),
            )

            if hidden or other or dcp or not_lossless:
                parts = []

                if other:
                    parts.append(
                        f"{other} listed under another category"
                    )

                if hidden:
                    parts.append(f"{hidden} cam or telesync")

                if dcp:
                    parts.append(f"{dcp} DCP rip{'s' if dcp != 1 else ''}")

                if not_lossless:
                    parts.append(f"{not_lossless} not lossless")

                music = category == "Music" and not_lossless

                found = (
                    f"{'No lossless release' if music else 'Nothing usable'} "
                    f"found for **{query}**. "
                    f"Hidden: {', '.join(parts)}.{detail}\n"
                    "Press **Watch for it** to be told when a "
                    f"{'lossless ' if music else 'proper '}"
                    "release turns up."
                    + (
                        f"\nPress **{self._reveal_label(ranked_results)}** "
                        "to see them anyway"
                        + (
                            f" (the best {len(ranked_results.not_lossless_results)})"
                            if len(ranked_results.not_lossless_results) < not_lossless
                            else ""
                        )
                        + "."
                        if self._reveal_button(
                            query, category, ranked_results, errors, ""
                        )
                        else ""
                    )
                )
            else:
                found = (
                    f"No magnet-capable results found for "
                    f"**{query}**.{detail}\n"
                    "Press **Watch for it** to be told when it turns up."
                )

            view.message = await interaction.edit_original_response(
                content=prefix + found,
                embed=None,
                view=view,
            )
            return

        embed = self._build_search_embed(
            query,
            category,
            ranked_results,
            errors,
        )

        if fallback_used:
            embed.description = (
                f"Results for **{query}**\n"
                f"Target category: **{category}**\n\n"
                f"Search broadened to **{searched_query}** "
                "because the exact search returned no results.\n\n"
                "Choose a release from the dropdown below. "
                "Results are ordered by recommendation score."
            )

        if prefix:
            embed.description = prefix + (embed.description or "")

        view = TorrentSearchView(
            owner_id=interaction.user.id,
            category=category,
            results=ranked_results,
            torrent_cog=self,
            query=query,
            reveal=self._reveal_button(
                query,
                category,
                ranked_results,
                errors,
                self._reveal_label(ranked_results, the=False),
            ),
            have=await self._music_have(category),
        )

        try:
            await interaction.edit_original_response(
                content=None,
                embed=embed,
                view=view,
            )
        except discord.HTTPException as ex:
            logger.exception(
                "[TorrentSearch] Failed to display results: %s",
                ex,
            )
            raise

        view.message = (
            await interaction.original_response()
        )

        logger.info(
            "[TorrentSearch] Returned %d result(s) for '%s' "
            "using query '%s', requested by %s.",
            len(ranked_results),
            query,
            searched_query,
            interaction.user,
        )
