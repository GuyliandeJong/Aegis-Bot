# Roadmap

What is planned, what is waiting on something, and what is built but not
yet proven. Shipped work is in the release notes
(`.github/releases/`), not here. Nothing on this page is a promise or a
date; an item moves to the release notes when it is merged.

## Planned

**GameVault integration.** Connect the bot to a
[GameVault](https://gamevau.lt/) server, the self-hosted library for
DRM-free games. The first step is read access to the library; what comes
after is decided once that exists. GameVault has a documented REST API
with API keys per user, so the bot needs no access to GameVault's files
for this.

**Game version tracking and repackaging.** Written, waiting to be tried
on the real library (branches `feature/gamevault-updates` and
`feature/gamevault-repackage`). Once a week the bot searches the PC
releases for the games you follow and posts the ones that look newer;
a finished update can be packed into an archive named like the file
GameVault already has, listed as a new version, and the unpacked
download removed through qBittorrent. Both parts are off until their
settings are set, and the first week is meant to be run with buttons
before turning on `GAMEVAULT_UPDATE_AUTO_DOWNLOAD` or
`GAMEVAULT_REPACKAGE_AUTO`. What the real library still has to show:
how many followed games get a useful match, what the baselines look like
(`scripts/research_gamevault_versions.py`), and which archive format and
path mapping fit. Pushing the new version to the GameVault app is not
possible: its API has no such call, so the bot only says that a new
version is in GameVault.

## Blocked

**Fluxer slash commands.** Alerts are mirrored to Fluxer, but commands,
buttons and dropdowns stay on Discord, because Fluxer does not support
slash commands and interactions yet. This moves when Fluxer adds them.

## Built, needs testing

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
