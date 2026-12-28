# Roadmap

What is planned, what is waiting on something, and what is built but not
yet proven. Shipped work is in the release notes
(`.github/releases/`), not here. Nothing on this page is a promise or a
date; an item moves to the release notes when it is merged.

## Planned

Nothing at the moment.

## Blocked

**Fluxer slash commands.** Alerts are mirrored to Fluxer, but commands,
buttons and dropdowns stay on Discord, because Fluxer does not support
slash commands and interactions yet. This moves when Fluxer adds them.

## Built, needs testing

**Music.** Discovery, the daily mixes, their downloads and the playlist
create and refill have run on a real server. Daily Jams has not: the
ListenBrainz calls for it (`playlists/createdfor` and `playlist/<id>`) were
checked against ListenBrainz's source only, and ListenBrainz makes the
playlist only once it has some listening. Neither have Jellyfin's play
counts as a second source for the mixes: how Jellyfin sorts and dates them
was checked against its source only. Nor has the rotation
(`MUSIC_ROTATE_DAYS`), which deletes albums nobody liked.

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
