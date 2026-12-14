# Checks

These scripts exercise the bot without Discord, qBittorrent, Jellyfin or
iDRAC. They run the real code against stand-ins on the local machine.

```bash
pip install -r requirements.txt
python tests/run_all.py
```

`python tests/run_all.py -v` prints each script's output;
`python tests/run_all.py expiry` runs only the scripts whose name
contains "expiry".

Run them before pushing a branch. They do not replace trying the change
on the real server: they show the code does what it was written to do,
not that Discord or another person's Jellyfin behaves as assumed.

## What each one covers

| Script | Covers | Stand-ins |
|---|---|---|
| `check_cam_releases.py` | Cam and telesync releases hidden for movies (not PC) and DCP rips hidden for movies and series, a note shown above the results, a search word never counted, whole words only, the setting, the text when only those exist, the "Watch for a better release" button, the watchlist ignoring releases already seen | Fake search results |
| `check_result_kinds.py` | Torznab categories read from a Jackett feed; a search showing only its own kind of content (games, music and adult releases hidden from Movies), unknown categories kept, the setting, the hidden count in the footer and the empty message, the watchlist using the same filter | Fake feed and results |
| `check_jellyfin_music.py` | Matching typed or torrent text to an album by its artist and name (a self-titled album does not claim another album, years and format words ignored), the Jellyfin lookup for Music, the "already available" embed, and "Now in Jellyfin" after an album downloads | Stubbed Jellyfin |
| `check_library_flow.py` | Reading title, year, season and episode from release names; the Jellyfin refresh and "Now in Jellyfin" message after a torrent completes | Local fake Jellyfin |
| `check_modules.py` | Every module loads; MODULES and missing settings decide what runs; the startup report shows no values; summary fields follow their module; bot.py stops without the Discord values | Real modules, stand-in environment |
| `check_music_playlists.py` | The daily Jellyfin mixes: the latest ListenBrainz listens, matching artists by id or name, one track per artist in turn, each playlist created once and refilled after (also when its id is lost, when it was deleted, when someone else has one with the same name, when too few tracks are found, when Jellyfin refuses), every incomplete setup, the nightly schedule and `/music mixes` | Local fake ListenBrainz and Jellyfin |
| `check_pc_library.py` | PC search looks in the games folder first: name matching, roman numerals, several edition words in a row, subfolder depth, an unset, missing or slow folder, the embed and button, the button going on to Jackett | Temporary folder, fake Jackett |
| `check_music_best_match.py` | Music search, best match: a release is accepted when its title holds every word asked for (accents, apostrophes and "The" ignored), is not a discography, is seeded and states a size under the limit; the first such release is taken and one already in qBittorrent is reported, not replaced by a worse one; the button appears on Music searches with a search text only and adds the right release in one press; results already in qBittorrent are marked; the hash list is asked only for Music and an unreachable qBittorrent gives none | Stubbed qBittorrent and search view |
| `check_music_flac.py` | Audio format read from title and category (FLAC spellings, other lossless such as APE and TAK, "Lossless + MP3", lossy), Music offering lossless releases only (also without a Music section, and `lossless_only` off), the button that shows the hidden releases (nothing found, some found, capped list, not for other categories), FLAC first in ranking, 24-bit above 16-bit, discographies below single albums (also for a preferences copy without the keys), other categories untouched, no `format` option on `/torrent search`, and a Music watchlist entry waiting for a lossless release | Fake search results |
| `check_monitors.py` | CPU and memory thresholds, alert cooldown, temperature recovery | Fake services and clock |
| `check_jellyfin_lookup.py` | Searching several Jellyfin servers, title and year matching | Fake HTTP |
| `check_server_health.py` | Power supplies, fans and voltages, the `/server` line, the weekly summary with outages, SSD wear, the heartbeat, `scripts/watchdog.sh` | Fake iDRAC data, clock, qBittorrent; fake `docker` and `curl` for the script |
| `check_torrent_controls.py` | Admin approval off and on (approve, reject, cancel, who may press what), `/torrent speed` | Fake qBittorrent and Discord objects |
| `check_torrent_extras.py` | `/torrent info` name matching, the watchlist (button, store, twice-daily check, notification, a title staying until it is downloaded, strict title matching), `/torrent cleanup` with paging, the free-space warning | Fake qBittorrent, Jackett results and channels |
| `check_wol_permissions.py` | `/wol`, and who may delete files | Fake Discord objects |
| `check_download.py` | Downloading a file: success, refusal, cut-off, no space, retry, a second download queued | Fake HTTP, real temp files |
| `check_series_flow.py` | Season picker to files on disk | Real discord.py and aiohttp, local fake Jellyfin |
| `check_backup.py` | `scripts/backup.sh`: archive contents and excludes, stopping and restarting containers, local and remote retention, failures, the status file; the summary's Backup line | Fake `docker`, `rclone` and `curl`, real `tar` on temporary folders |
| `check_discord_http.py` | The download button through discord.py's request code | Local fake Discord API |
| `check_seasons_subtitles.py` | Missing seasons and episodes, reusing an existing season folder, subtitle reporting, separate subtitle files | Two local fake Jellyfin servers |
| `check_summary_new_content.py` | The weekly summary's "New in Jellyfin" field: grouping movies and episodes per server, paging by DateCreated, a server that does not answer, the overflow thread, turning it off | Two local fake Jellyfin servers |
| `check_cleanup_view.py` | `/torrent cleanup` picker: choosing every ✅ torrent on all pages at once, and clearing it | Fake interaction |
| `check_container_updates.py` | The weekly summary's Container updates field: Watchtower's log (logfmt, pretty, json), matching images to containers, linked restarts, the week's window, overflow to the thread, missing Portainer or Watchtower | Local fake Portainer with a framed log stream |
| `check_env_example.py` | `.env.example` lists every setting the code and scripts read and nothing else, no name twice, a section per module that names its required settings, sub-headings in long sections; the same rules caught on deliberately bad samples | The real files |
| `check_esxi.py` | ESXi over the vSphere SOAP API: login, datastores, VMs, logout; datastore and VM alerts; host not reachable | Local fake ESXi `/sdk` |
| `check_maintenance.py` | Maintenance mode: muted levels, critical alerts passing, activity log, restart, expiry by the monitor and by the next alert, the end message, ending early | Fake channel |
| `check_uptime.py` | Public service checks: 4xx is up, 5xx/timeout/refused/expired certificate is down, alert after two failures, back up with duration, certificate warning and critical once, renewal, restarts, feature off | Local HTTP and HTTPS servers with test certificates in `tests/certs/` (test CA, keys committed on purpose), moved clock |
| `check_fluxer.py` | Alerts mirrored to a Fluxer webhook: off when not set, the embed per level, readable timestamps and mentions, limits, slow or failing Fluxer not delaying Discord, limited logging | Local fake Fluxer webhook |
| `check_expiry.py` | Messages disabling their buttons after the timeout | Local fake Discord API |
| `check_help.py` | `/help`: which commands an administrator, a member and a `/container` user see, the grouping, one command in detail, autocomplete, embed limits on a large tree | Fake command tree of real discord.py objects |
| `check_private_replies.py` | `/wan`, `/server`, `/idrac` and `/network` reply only to the person who ran them | Reads the source; runs nothing |
| `check_jellyfin_extras.py` | Episode comparison, matching series between libraries, quality and the better-copy note, the daily new-content alert and its picker, the download queue | Two local fake Jellyfin servers, fake channel and clock |
| `check_stall_hours.py` | The stalled-torrent alert waits `TORRENT_STALL_HOURS` (default 24) and fires once | Fake qBittorrent list, fake clock |
| `check_alert_escaping.py` | Torrent and GameVault names with underscores reach Discord escaped (new game, completed and error alerts) | Fake notification service |
| `check_summary_thread.py` | The weekly summary goes in a dated thread under a short note; without thread permission the note is removed and the summary is posted in the channel | Fake channel, message and thread |
| `check_restart.py` | Buttons marked expired after a restart, the shared torrent list, pruning removed torrents, GiB sizes, the startup service check | Fake channel, local fake qBittorrent, Jackett and Jellyfin |
| `check_seed_cleanup.py` | The weekly "seeded enough" suggestion: schedule, list and overflow, administrators only, removal keeping files, dismiss, timeout and restart note | Local fake qBittorrent, fake channel and interactions |
| `check_requesters_links.py` | Who is mentioned per torrent, and Google share links | Local fake Google and Wikidata |
| `check_no_peers.py` | The no-peers watchdog: counting, the alert, the restart through Portainer, grace period, restart limit, recovery, state across restarts, the alert when qBittorrent does not answer for a long time (once, with the downtime when it returns, silent for a short outage), the cases where it stays quiet, the `/torrent status` Peers field and the weekly summary line | Local fake qBittorrent and Portainer |
| `check_recheck_notifications.py` | A finished torrent is not announced again after a recheck, missing files or a power cut; it is when it is downloaded again or gets a new completion time | Fake qBittorrent list |
| `check_transcode_alert.py` | The Jellyfin transcode alert: one warning per transcoded stream after two checks, the text, direct play and blips ignored, audio-only off by default, a silent server, another server ignored, state across a restart, the weekly summary line | Local fake Jellyfin |
| `check_release_notes.py` | Release notes per version: a version's own notes before the shared install notes, placeholders replaced, a tag that is not a version refused, every notes file in the repository reads correctly | `scripts/release_notes.sh` in a temporary folder |
| `check_alert_test.py` | `/alert test`: the posted test alert per level, administrators only by default, muted by maintenance except critical, and the reply when nothing was posted | Fake alert channel and interaction |
| `check_seed_rules.py` | Seeding targets per category: parsing `SEED_CATEGORY_RULES`, categories without a rule, each torrent judged by its own category, the overview wording, damaged settings | Pure functions |
| `check_dead_torrents.py` | Dead torrent removal: off by default, the no-progress timer, progress or another state resetting it, paused and finished torrents never dead, removal with or without files, a failed removal retried, timers across a restart | Local fake qBittorrent |
| `check_status.py` | `/status`: monitor health recorded by the monitor manager (success, failure, timeout, silence), modules on and off with the reason, maintenance, the last 24 hours of alerts, the title, administrators only | Fake interaction, stubbed monitors |
| `check_health_endpoint.py` | The health endpoint: off when unset, 200 while healthy, 503 degraded or down, counts only, other paths refused, a busy port retried | Local port 18201 |
| `check_bot_restart.py` | `/bot restart`: allowed users and Portainer set up, the confirmation only the same person can press, the restart request to the bot's own container (also when protected), the three ways of recognising that container (mount id, hostname, name), cancel, `/container` still refusing it, and the cases where it cannot work | Local fake Portainer |
| `check_quiet_hours.py` | Quiet hours: the window formats and boundaries, which alerts are held, the summary when the window ends (by the monitor and by the next alert), restarts, maintenance taking precedence, nothing posted when nothing was held | Fake alert channel, stubbed clock |
| `check_ups.py` | The UPS monitor: outage, low battery, restored with its duration, replace battery, an unreachable NUT server and an outage ending while it is unreachable, an unknown UPS, missing variables, state across a restart, the weekly power line, off without `NUT_HOST` | Local fake NUT server (port 18203) |
| `check_image_updates.py` | Images with updates: current and outdated images, an image shared by two containers asked once, local and digest-pinned images and a silent registry skipped, stopped containers ignored, the weekly field (text, off, not configured, nothing comparable) | Local fake Portainer (port 18204) |
| `check_smart.py` | The SMART disk monitor: healthy and failing disks, sector baseline and growth, pending sectors, NVMe wear, critical flags and media errors, unreadable and sleeping disks, smartctl missing, state across a restart | A fake `smartctl` script |
| `check_pc_editions.py` | PC searches without the edition words: the extra search, the merged list without duplicates, relevance on the game's name with an edition bonus, no change for other categories or queries without edition words, a failing second or first search | Stubbed Jackett search |
| `check_bot_update.py` | `/bot update`: off until `REMOTE_UPDATE`, the branch a required option with suggestions, allowed users only, invalid branch names refused, the reply removed again after a few seconds, the branch suggestions (valid names and patterns, branches on origin that match, GitHub's list cached and refreshed in the background, newest activity first, with local files as fallback, only for allowed users), the confirmation only the same person can press, the request file written on confirm and not on cancel, an unwritable data folder | Fake interaction, temporary data folder |
| `check_gamevault.py` | GameVault: the API key sent (not to `/status`), recent and search (title matches first), counts, refused keys, timeouts, bad answers and a server that is down, re-indexing when the server answers with no body, the startup check, the new game alert (silent first check, ten listed at most, off switch, a restart, a server that was down) and the `/gamevault` commands | A local fake GameVault server |
| `check_gamevault_updates.py` | GameVault update tracking: versions and builds in names, the `(v1.0.0)` placeholder, what counts as newer (and what never does), the library grouped by game, the baseline, which games are followed (play states, pins, mutes), the Jackett check, the weekly monitor (off by default, once a week, each release once, a pair of buttons per game, auto-download only when sure) and the track, untrack, tracking, updates and repackage commands (the game of updates is required; repackage queues a finished download for the button, also as a new game under a typed title, and refuses an ambiguous or empty one), and a command that fails or never finishes still answering; the torrent suggestions of repackage following the typed game (a light filter that lists everything when nothing resembles it) and a note when the chosen download does not look like the title | Fake GameVault, Jackett and qBittorrent |
| `check_gamevault_audit.py` | The library audit: only the library folders are read, archives without a type tag or a real version (a build or date label such as `(v21737428)` counts) are named, the same game at the same version twice and lower versions next to a higher one are found, leftover `.partial` files and empty folders are listed, hidden entries, symlinks and other files are ignored, nothing is changed, and the command is for administrators, needs `PC_GAMES_DIR` and attaches a long list. |
| `check_gamevault_versions.py` | Finding a game's real version inside its archive: read as written from the top folder or a setup file (1.07.1, not 1.7.1), builds, placeholders ignored, the name suggested with the version in front of the type tag, zip and tar read by name only, unreadable archives listed apart, nothing changed, and the command for administrators with a cap and a long list attached. |
| `check_music_discovery.py` | Music discovery from ListenBrainz: the three API calls read with a token that never shows in an error, no statistics yet, a list wrapped in an object, an artist with no id left out as a seed, unknown and refused answers, new artists scored from the most played ones, live and compilation albums skipped, a release taken only when it is that album (not a discography, seeded, not too big), a preview mode that adds nothing, a download mode that adds, remembers who it is for and stops at the weekly album and size limit, artists with no release put aside, a torrent already in qBittorrent not added twice, a failed ListenBrainz retried in an hour, and `/music picks` and `/music run`. |
| `check_gamevault_repackage.py` | Repackaging a finished update: the archive named after the file you have (version replaced, tags kept), the format following the library, zip, tar and 7z archives checked against the download (and caught when a file or size differs), free space, nothing written outside the target folder, which downloads are offered and only once, the button and AUTO, GameVault listing the archive before the download is removed, and every failure leaving the download alone, and new games found by themselves (not the downloads that were already finished, none that GameVault already has, a folder of their own, the re-index right after packing), and releases that are not games (update-only, soundtrack, crack, demo) left out of new-game detection and the backlog, what is left in the PC folder (scan of the top level, by group, long lists attached), the metadata check of packed new games (wrong match, no cover, no provider, unreported fields never a problem, too early, not listed), the packing window (queued outside it, started when it opens, the overrides, a queued job that waits again), the delete-old preview that deletes nothing, a backlog queued by the command packing without the button, the progress bar of a running pack (percent, speed, time left, shown only for a pack that lasts, ended with the packing) | Real archives in a temporary folder; fake qBittorrent and GameVault |
| `check_update_host.py` | The host side of `/bot update`: settings only from the root-owned file (never `.env`, never executed), the container's mounts checked before every update (writable project or parent, the Docker socket, privileged), the branch allowlist (names and * patterns, malformed lists refused, a pattern never expanded as a file glob) and cooldown, symlink, FIFO and oversized requests, branch names that are attacks, failures reported, the webhook embeds (valid JSON even with hostile git output, the branches line, one message edited instead of a new one per event, a deleted message, a thread webhook, the overview of earlier updates), and the installer copying a root-owned script, writing the suggested branches without following a planted symlink, and refusing unsafe mounts | Stubbed `git`, `docker` and `curl` |
| `check_vpn.py` | The VPN check: leak alert with masked addresses, the disconnected warning and recoveries, qBittorrent before 5.1, the `/torrent status` VPN field | Local fake qBittorrent, stubbed WAN IP |

`isolate.py` points the bot's state files at a temporary folder, so a
check never writes to `/app/data`; checks import it after the project
modules.

The first four replace `discord` and `aiohttp` with `stubs.py`, so they
also run without the requirements installed. The others need them.

## How passing is decided

The scripts print what happened; they are written to be read. A script
passes in `run_all.py` when it exits cleanly, prints no traceback, and
its output contains the lines listed for it in `EXPECTED` at the top of
`run_all.py`. When behaviour changes on purpose, update those lines.

The scripts use fixed local ports 18096 to 18100.

Nothing here contacts the internet. A live check of a share link needs
Google and Wikidata, and Wikidata blocks a client for about 100 seconds
after a burst of requests, so do that sparingly and by hand.
