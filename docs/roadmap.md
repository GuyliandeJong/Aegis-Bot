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

**Game version tracking and repackaging.** Depends on the GameVault
integration. Once a week the bot checks whether a game in the PC library
has a newer version as a torrent, downloads it, repackages it into an
archive GameVault accepts (a zip, 7z or tar named the way GameVault
reads versions from) and makes it available there. The new version can
then be pushed to your local client so it stays up to date. The open
problem is detecting a newer version reliably from release names; that
needs to be settled before any code.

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
