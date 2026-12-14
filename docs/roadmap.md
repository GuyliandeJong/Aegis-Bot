# Roadmap

What is planned, what is waiting on something, and what is built but not
yet proven. Shipped work is in the release notes
(`.github/releases/`), not here. Nothing on this page is a promise or a
date; an item moves to the release notes when it is merged.

## Planned

**ListenBrainz's own playlists.** ListenBrainz makes "Daily Jams",
"Weekly Jams" and "Weekly Exploration" playlists for each user. The bot
could mirror them into Jellyfin with the tracks you own. Not started: the
endpoint to fetch them is not confirmed, and Jellyfin's own ListenBrainz
import may already do part of it.

**A play-count fallback for the daily mixes.** The mixes read your
listening from ListenBrainz. For listening that never reaches it, Jellyfin
keeps a play count per track, which could seed the mixes. Not started.

## Blocked

**Fluxer slash commands.** Alerts are mirrored to Fluxer, but commands,
buttons and dropdowns stay on Discord, because Fluxer does not support
slash commands and interactions yet. This moves when Fluxer adds them.

## Built, needs testing

**Music.** Discovery, the daily Jellyfin mixes and the downloads for what
the mixes lack are covered by the checks against fake servers. On a real
server the ListenBrainz calls, the album lookup in Jellyfin and the best
match button work; the playlist calls (`/Artists`, the track lookup and
the playlist create and refill) were checked against Jellyfin's source
only, and the picks need listening history in ListenBrainz before they
say anything. `MUSIC_PLAYLISTS_DOWNLOAD` has not yet run for a night.

**GameVault packing.** Packing finished downloads, the backlog and new
games have run on a real library. Not yet run there: deleting lower
versions (`GAMEVAULT_REPACKAGE_DELETE_OLD`, start with `dry`), the
packing window, and the metadata check, which was written from GameVault's
17.2.0 source. Pushing a new version to the GameVault app is not possible:
its API has no such call, so the bot only says that a new version is in
GameVault.

**UPS monitoring (NUT).** Alerts for a power outage, a low battery and a
battery to replace. Covered by the checks, but not yet run against a real
UPS.

**SMART disk health.** Hourly `smartctl` checks. It needs the disks and
the `SYS_RAWIO` and `SYS_ADMIN` capabilities in the compose file and an
image rebuild, and `SYS_ADMIN` weakens the container's isolation, so it
is off until you set it up. Not yet run on a real server.

## Small

**Disk usage alert layout.** CPU and temperature alerts share one layout;
the filesystem alerts do not match it yet.
