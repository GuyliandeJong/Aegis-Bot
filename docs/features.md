# Features

What each part of Aegis-Bot does, in detail. Every feature belongs to a
module (see the README); a module whose settings are not filled in is
off, and its commands and alerts do not exist.

## Commands

| Command | What it does | Who can use it | Module |
|---|---|---|---|
| `/torrent search` | Checks Jellyfin first (or the PC games folder for PC), then searches Jackett and adds the chosen result to qBittorrent; Cancel removes the message; Music searches offer lossless releases only, FLAC first | Everyone | torrents |
| `/torrent add` | Adds a magnet link to qBittorrent | Everyone | torrents |
| `/torrent list` | Lists torrents, with filter, sort and live refresh | Everyone | torrents |
| `/torrent info` | Details and controls for one torrent | Everyone | torrents |
| `/torrent status` | qBittorrent version, transfer totals, whether it is behind its VPN and how many DHT nodes it sees | Everyone | torrents |
| `/torrent watchlist` | Titles you are waiting for; remove them | Everyone (own list) | torrents |
| `/torrent cleanup` | Finished torrents by ratio and seeding time; remove them | Administrators | torrents |
| `/torrent speed` | Show qBittorrent's speed limits; switch between normal and slow | Everyone sees; administrators switch | torrents |
| `/cpu`, `/memory`, `/filesystems`, `/network` | Live readings from the host | Everyone | host |
| `/storage`, `/temperature`, `/idrac` | RAID, sensors and iDRAC details through Redfish | Everyone | idrac |
| `/server` | Server model, service tag, BIOS and OS through Redfish | Administrators | idrac |
| `/esxi` | ESXi datastores (usage), virtual machines (running or not) and their snapshots | Administrators | esxi |
| `/maintenance start`, `end`, `status` | Mutes all alerts except critical ones for 30 minutes to 24 hours, ends it early, shows what was muted | Administrators | general |
| `/minecraft` | Minecraft servers: online or not, version, players and latency | Everyone (private reply) | minecraft |
| `/wan` | Public IP address | Administrators | wan |
| `/wol` | Wakes the configured computer, or reports that it is already awake | Administrators | wol |
| `/pc shutdown` | Shuts the configured computer down after a confirmation and reports whether it turned off; needs Sleep-on-LAN on the computer (see below) | Administrators | wol |
| `/gamevault status` | Whether GameVault is up, its version and how many games it holds | Everyone | gamevault |
| `/gamevault search`, `/gamevault recent` | Games by title; the games added last | Everyone | gamevault |
| `/music picks` | The albums the bot picked for you, and what is left of this week's limit | Everyone (private reply) | music |
| `/music keep` | Keeps an album the bot downloaded, so the rotation does not delete it | Administrators | music |
| `/music kept` | The albums and songs you like in Jellyfin, and what you kept | Everyone (private reply) | music |
| `/music run` | Picks music now instead of waiting for the next run | Administrators | music |
| `/gamevault reindex` | Makes GameVault read its games folder again | Administrators | gamevault |
| `/jellyfin playing` | What is being played on your own Jellyfin server now: who, on which device, progress, and whether it transcodes and why | Administrators (private reply) | jellyfin |
| `/jellyfin movies` | Looks up a movie on all Jellyfin servers, with watched state; the title has autocomplete | Everyone (private reply) | jellyfin |
| `/container` | Lists, inspects and controls Docker containers through Portainer: `list`, `info`, `logs`, `start`, `stop`, `restart`, `kill`, `remove` | Only the users in `PORTAINER_ALLOWED_USER_IDS` | containers |
| `/status` | The bot's health at a glance: modules on and off, maintenance, alerts of the last 24 hours, failing or silent monitors | Administrators (private reply) | general |
| `/alert test` | Posts a test alert of a chosen level to the alert channel | Administrators (private reply) | general |
| `/alert history` | The problems and other alerts of the last 60 days, with filters and search | Administrators (private reply) | general |
| `/bot restart`, `/bot update` | Restarts the bot's own container through Portainer; or fetches a branch on the server and restarts the bot with it, like `git try` (needs the host service), each after a confirmation | Users in `PORTAINER_ALLOWED_USER_IDS` (private reply) | containers |
| `/ping`, `/hello` | Checks that the bot responds | Everyone | general |
| `/help` | Lists the commands you can use, by area; `/help <command>` shows one command's options (autocomplete) | Everyone (private reply) | general |

`/wan`, `/server`, `/idrac`, `/network`, `/esxi` and `/minecraft` reply
privately: only the person who ran the command sees the answer.

"Administrators" is Discord's administrator permission, set as the
command default. It can be changed per user or role in Discord under
Server Settings > Integrations.

`/help` builds its list from the commands the bot has loaded, so a new
command shows up without changes. It leaves out what the person cannot
run: administrator commands for members, `/container` and `/bot` for anyone
not in `PORTAINER_ALLOWED_USER_IDS`, and `/torrent cleanup` for
non-administrators. It goes by the command defaults and does not see
changes made under Server Settings > Integrations.

Inside `/torrent info`, removing a torrent is open to whoever requested
it. Removing a torrent together with its files requires administrator
permission.

The panel under `/torrent info` stops answering three minutes after the last
press, and its information refreshes by itself every ten seconds until then
or until the torrent is done. **Refresh (+10 min)** refreshes the information
at once and keeps the panel for ten more minutes from the press; press it
again to go on. Only the person who opened the panel can press it.

When the torrent finishes, the panel is deleted, so the channel does not keep a
"Seeding" panel for every download ("Torrent Completed" is the record). A
panel whose buttons expired before that goes 2 minutes later (see "Replies
remove themselves"). `TORRENT_INFO_REMOVE_WHEN_DONE=false` keeps every panel.

**A channel for the download messages.** `TORRENT_CHANNEL_ID` (the id of a
channel the bot can post in, copied like `ALERT_CHANNEL_ID`) sends the messages
about downloads there instead of to the alert channel: started, completed,
stopped, stalled and errored torrents, dead torrents, the seeding cleanup, and
the music jobs' "New Music Picked" and "Now in Jellyfin". The VPN, no-peers and
qBittorrent-unreachable alerts and every other alert stay in the alert
channel. The replies to your own commands stay where you typed them. An id that
is not found falls back to the alert channel, with a warning in the log.
Held-back messages of the quiet hours are summarised in the alert channel.

### Replies remove themselves

The channel you give commands in stays empty: a reply is deleted 2
minutes after it was last changed (`COMMAND_REPLY_MINUTES`; `0` keeps
every reply). This covers every command, messages that buttons post
in public, and a watchlist notification from the moment you press **Show
results**: it then becomes the search and the panel of the torrent.

A reply that is in use stays until it no longer is, and the 2 minutes
start then: its buttons still work, a Jellyfin download reports its
progress in it, or the command or button press is still being worked on. The panel of
`/torrent info` therefore goes 2 minutes after its buttons expire;
**Refresh** keeps it for another 10 minutes.

These stay:

- Alerts, summaries, packing progress and everything else the bot posts
  by itself, in any channel. The update overview of `/bot update` is one
  of these.
- Everything in the alert channel (`ALERT_CHANNEL_ID`) and the channel for
  downloads (`TORRENT_CHANNEL_ID`), replies to commands given there and
  results opened with an alert's buttons included. Alerts go when you press
  Seen (see "Alerts stay until you have seen them"); delete the others by
  hand. Give commands in another channel to have the replies removed. Only a `/torrent info` panel still
  goes when its torrent is done (`TORRENT_INFO_REMOVE_WHEN_DONE`).
- Torrent requests that wait for approval, were rejected or expired: the
  person who asked may read the answer much later.
- The note on a Jellyfin download that a restart cut off.
- Torrent panels, with `TORRENT_INFO_REMOVE_WHEN_DONE=false`.

Public replies are also removed after a restart. Private ones ("Only you
can see this") can only be deleted within 15 minutes of the command and
not after a restart; one that is missed goes away when you dismiss it or
restart Discord.

## Torrent search and Jellyfin

For the Movies, Series and Music categories, `/torrent search` asks every
configured Jellyfin server before searching for torrents. For Music the
servers' albums are compared, not their names: the text must hold the
artist and the album ("Solar Fields Movements"), so an artist alone, or
an album name alone, goes straight to the torrent search. A year, a unit
such as 24bit, text in square brackets, a trailing `-GROUP` or a format
word such as FLAC around the names does not count against the match, but
any other word does: "Weezer Pinkerton" is not the album "Weezer" and
"Solar Fields Movements 2" is not "Movements". A name equal to the
album's own folder name always matches, and when two albums fit the
closer one is shown. The hit shows as "Solar Fields — Movements (2005)"
with the same Search for torrent button.

```text
/torrent search <title>
        |
        v
Ask all Jellyfin servers
        |
        +-- Primary server has it ......... "Already available on <server>"
        |                                   [Search for torrent]
        |
        +-- Only another server has it .... "Available on <server>"
        |                                   [Download from <server>]
        |                                   [Search for torrent]
        |
        +-- Primary has the series, but
        |   another server has more
        |   seasons or episodes ........... "<server> has more seasons"
        |                                   or "<server> has more episodes"
        |                                   [Download missing from <server>]
        |                                   [Search for torrent]
        |
        +-- Nobody has it ................. Jackett search results
```

Instead of a title, a Google share link (`https://share.google/…`) can
be pasted as the search. The bot reads the title from the link and asks
Wikidata for the year and whether it is a film or a series. For a film
the year is added to the search; if the chosen category does not match
(a series searched under Movies, or the reverse), the right one is used.
Only share links are accepted, and the Google results page itself is
never downloaded.

The primary server is `JELLYFIN_1`. The download button only appears
when a library folder is configured for the category.

### PC games you already have

For the PC category, `/torrent search` looks in a folder of games
before it searches Jackett. Set `PC_GAMES_DIR` to that folder as the
bot's container sees it; empty turns the check off, and it does not
need the jellyfin module.

- Every folder directly in it counts as a game, and so do installers
  and disc images (`.iso`, `.zip`, `.rar`, `.7z`, `.exe`, `.msi`,
  `.img`); notes or pictures next to the games are ignored. By default
  nothing deeper is read: see `PC_GAMES_DIR_DEPTH` below. Names are
  cleaned like torrent names, so
  `Cyberpunk.2077.v2.1-GOG` is found as "Cyberpunk 2077" and
  `Game.iso` as "Game".
- Every word you type must be in the name, so "Chop" and "Chop Chop"
  both find "Chop Chop Inc (2026)", and "the" or "of" may be left out.
  "Hades" also lists "Hades II": the answer shows the names and the
  button searches anyway, which beats missing a game you have.
- Words like "Game of the Year Edition", "Deluxe Edition" and "GOTY"
  are ignored on both sides, and numbers count: "Football Manager 2024"
  does not match 2025.
- Roman numerals from II to XX are read as numbers on both sides, so
  "Hades 2" finds "Hades II" and "Diablo IV" finds "Diablo 4". A single
  letter stays a letter: "Mega Man X" is not game 10.
- **Subfolders:** with `PC_GAMES_DIR_DEPTH=2` (1 to 3, default 1) the
  folders found are searched too, for games kept under a publisher or a
  letter. A hit in a subfolder is shown with its path
  (`Publisher/Game`). Deeper levels can also list a folder inside a game
  whose name matches the search, such as `Binaries`, which is why the
  default is 1. Folders that are links are not entered.
- A missing, unreadable or slow folder (more than 10 seconds) is logged
  and the torrent search goes on.

The container must see the folder. With the read-only `/:/host:ro`
mount from `docker-compose.example.yml`, it is under `/host`; check
with `docker exec aegis-bot ls "/host/<path to the folder>"`. A folder
on a network share mounted after the container started does not show
up there: add a read-only volume for it instead.

### Downloading from another Jellyfin server

- Movies are copied to `JELLYFIN_MOVIES_DIR/<Title (Year)>/`.
- Series ask for a season and copy only that season to
  `JELLYFIN_SERIES_DIR/<Title (Year)>/Season NN/`.
- Original file names are kept.
- A file is written as `<name>.part` and renamed once complete.
- Files that already exist are skipped, never overwritten, so a season
  that stopped halfway can simply be requested again.
- New folders and files get the owner of the library folder.
- Progress is shown in Discord, the requester is mentioned at the end,
  and the primary library is refreshed.
- One download runs at a time. Further requests wait in a queue; their
  message shows their place and updates when it changes.

For a series already in the primary library, the episodes of both
servers are compared by season and episode number. Whole missing
seasons and single missing episodes are offered. They are copied into
the folders the series already uses, including an existing season
folder whatever it is called. A season in which your library has an
episode without a number is never offered partly, because that file
might be one of the "missing" ones.

### PC searches and edition names

A game is often released under a title that leaves out the edition you
typed. For the PC category, `/torrent search` therefore also searches
without the edition words ("Phantom Blade Zero - Digital Deluxe
Edition" is also searched as "Phantom Blade Zero"), at the same time as
the exact search, and merges the two lists, a release found by both
appearing once. The words left out are "Edition" with any words before it
("Digital Deluxe Edition", "Game of the Year Edition", "Collectors
Edition" and similar) and "GOTY". The footer of the result list says
"also searched ..." when the extra search was run.

Relevance is judged on the game's name, so a release that leaves the
edition out is not scored as a partial match, and a release that names
the edition you searched for gets 10 points ("edition match") and
usually ranks first. Other editions of the game are listed too; the
sizes and versions in the titles tell them apart. The extra search is
only made when something is left to search for, and not for the other
categories. If it fails, the results of the exact search are kept. The
games folder check (`PC_GAMES_DIR`) ignores the same words, several in a
row.

### Quality

For movies, the availability message shows each server's copy as
resolution, codec, size and score, for example
`1080p · HEVC · 8.20 GiB · score 55`. The score is the Movies rules in
`config/torrent_preferences.json` (resolution plus codec, the same
scores used to rank torrents). A line below says which copy fits your
preferences best, or that they are equal. The bot never replaces
library files; that is left to you.

### New episodes on another server

Once a day the bot compares every series in the primary library with
the other servers and posts in the alert channel which ones have new
seasons or episodes there. Series are matched by their TVDB, TMDB or
IMDb id, or by title and year. Only what was not reported before is
posted. Anyone can pick a series from the list; the bot then posts the
usual download message for that person.

```text
JELLYFIN_NEW_CONTENT_ALERTS=true   # false turns it off
JELLYFIN_NEW_CONTENT_HOUR=10       # hour of the day, container time
```

### Subtitles

The preferred subtitle language is `SUBTITLE_LANGUAGE` (default
English).

- For a movie, the availability message says whether the other server
  has subtitles in that language, and whether they are inside the video
  file or a separate file.
- For a season, the progress and result messages say how many episodes
  have them.
- Subtitles inside the video file come along with it. A separate text
  subtitle file in the preferred language is saved next to the video as
  `<video name>.<language>.srt`. Image-based subtitle files are not
  copied.

Torrent search results say nothing about subtitles: Jackett provides
only the release name, not the files inside.

Missing subtitles for movies in the primary library are fetched through
Jellyfin's subtitle providers, so the Open Subtitles plugin must be
installed and logged in on that server:

- When a downloaded movie shows up ("Now in Jellyfin"), the bot first
  asks Jellyfin to search its providers in `SUBTITLE_LANGUAGE` and
  download the best result, and the message says what happened
  ("Subtitles: English added from Open Subtitles.").
- Once a day at `SUBTITLE_HOUR` (default 6), up to
  `SUBTITLE_DAILY_LIMIT` movies already in the library get the same,
  newest additions first. A movie without results is tried again after
  30 days; a refused download (the provider's daily limit) ends the
  run and is tried again the next day.
- The best result is an exact match for the file first, then the
  `SUBTITLE_HEARING_IMPAIRED` preference, then the most downloads.
  Forced and machine-translated subtitles are never taken.
- The weekly summary shows what was added.

Series episodes get the same with `SUBTITLE_SERIES` (default on): a
single downloaded episode right away, season packs and existing
episodes in the daily run, which they share with movies.
`SUBTITLE_AUTO_DOWNLOAD=false` turns all of it off.

The other server's API key must be allowed to download media.

### Transcoding alert

When playback on your own Jellyfin server (server 1) makes Jellyfin
transcode the video, "Jellyfin Is Transcoding" is posted: the title,
the person, the device and Jellyfin's reasons in plain words ("video
codec, container"), and the resolution it transcodes to. Transcoding
costs CPU or GPU, and usually means the player cannot handle the file;
the reasons say what to fix (another client, a different file, burned-in
subtitles turned off).

- The server is asked every 30 seconds. A stream must be transcoded for
  two checks in a row, so Jellyfin switching to direct play right after
  the start does not alert. One alert per stream; after two checks
  without transcoding it is forgotten, so a later transcode alerts
  again. A server that does not answer changes nothing.
- When the transcoding stops, "Jellyfin Transcoding Stopped" is posted
  (as a recovery) after two checks without it: the title, the person,
  the device, how long it lasted, and whether the stream carries on
  without transcoding the video or playback ended. A transcode too
  short to alert gets no message.
- Audio-only transcoding (the video is passed through) is cheap and
  only reported with `JELLYFIN_TRANSCODE_AUDIO_ALERTS=true`. A server
  that does not say whether the video is passed through counts as video
  transcoding.
- Only server 1 is watched; the other servers are usually someone
  else's. `/jellyfin playing` shows the same information on demand.
- `JELLYFIN_TRANSCODE_ALERTS=false` turns it off. Whether transcoding
  uses a GPU depends on your Jellyfin settings (hardware acceleration);
  the bot only reports that it happens.

### Movies on all servers

`/jellyfin movies <title>` looks a movie up on every Jellyfin server:
each match once, with the servers it is on and whether it was watched
there (✅ watched, ⚪ not watched). While you type the title, Discord
suggests matching titles from all servers with these marks; the list
behind the suggestions is at most ten minutes old, the reply itself is
read fresh. Movies are matched across servers by their TMDb or IMDb id,
otherwise by title and year.

Watched state is per Jellyfin user: set `JELLYFIN_<n>_USER` to your
user name on each server. A server without it shows ▫️, and the reply
says which setting is missing or which user was not found. The reply
is private.

### Cam, telesync and other kinds of release

Jackett is searched without a category, so a search for a film also
returns games, soundtracks and adult releases whose titles match. Each
release carries Torznab category numbers from its indexer (2xxx movies,
3xxx audio, 4xxx PC, 5xxx TV, 6xxx adult), and the bot uses them:

- **Other kinds are hidden.** Movies and Series show movies, TV and
  uncategorised ("Other") releases; PC shows PC and Other; Music shows
  audio and Other. A release with no category, or only an indexer's own
  numbers (100000 and up), is kept, since nothing says it is wrong.
- **Cam and telesync are hidden for Movies.** Words such as `CAM`,
  `CAMRip`, `HDCAM`, `HDTS`, `HDTC`, `TS` and `TELESYNC`. A word of the
  search itself is never counted: looking for the film "Cam" still
  finds it. PC, Series and Music are not filtered for these.
- **DCP rips are hidden for Movies and Series.** A DCPRip is made from a
  cinema's digital projection package, so it is a cinema release and not
  a home release. Words such as `DCPRip`, `DCP.Rip` and `DCP` count, as
  whole words only, and a word of the search itself is never counted.
  PC and Music are not filtered for this.

The footer of the results says how many were hidden. When nothing is
left, the message says why ("Hidden: 2 listed under another category,
1 cam or telesync, 2 DCP rips") and offers **Watch for it**.

In `config/torrent_preferences.json`, `reject_low_quality` (cam,
Movies only), `reject_dcp_rips` (Movies and Series by default) and
`hide_other_kinds` (per category) under a category turn each filter off; a copy of the file in `data/` overrides the
default. The bot's log says what was hidden and under which category
numbers (`Hid N Movies result(s) ... listed under other categories`).
How an indexer maps its own categories decides what is hidden: Jackett's
definitions put adult releases of 1337x and The Pirate Bay under 6xxx,
for example, but RuTracker has no adult category.

### Music and lossless

A Music search offers lossless releases and nothing else, FLAC first. The
bot reads each release's audio format from its title and its category:
`flac` (the title names FLAC, in any spelling such as `[FLAC 24-96]`,
`FLAC24` or `24bit-FLAC`), `other lossless` (APE, ALAC, WavPack, TAK,
TTA, WAV or DSD), `lossless` (filed under Audio/Lossless, called
"lossless" or marked 24-bit or hi-res such as `[24-96]`, codec not
named), `lossy` (MP3, AAC, OGG, Opus, or an
Audio/MP3 category) or `unknown`. A title that names a lossless format
is lossless even when it also mentions MP3 ("Lossless + MP3"); a title
that names only a lossy format beats the category, because indexers file
mixed releases under Audio/Lossless.

- **What is offered:** `flac`, `lossless` and `other lossless`. Hidden
  are lossy releases and releases that say nothing about their format.
  The footer says how many were hidden ("2 hidden (not lossless)").
- **RuTracker's Hi-Res forums count as lossless.** Jackett files them
  under plain Audio and adds the forum as a custom category (100000 plus
  the forum number), and their titles often name no format, such as
  `[TR24][OF] Artist - Album - 2026 (Alternative Metal)`. The 15 forums
  whose name contains "Hi-Res" in Jackett's RuTracker definition are
  listed in `RUTRACKER_HI_RES_FORUMS` in `search.py`; the rule only
  applies to results of `rutracker`, and a lossy word in the title still
  wins. A forum RuTracker adds later is not known until the list is
  updated.
- **Ranking:** FLAC first, then lossless, then the other lossless
  codecs; the result line says why ("FLAC", "lossless", "lossless, not
  FLAC"). The points are `format_scores` under Music in
  `config/torrent_preferences.json`.
- **24-bit above 16-bit:** among lossless releases, one that says 24-bit
  (`24bit`, `[24-96]`, Hi-Res, or one of RuTracker's Hi-Res forums)
  scores `bit_depth_scores` `24-bit` (default +10) and one that says
  16-bit (`16bit`, `16-44`, `16/44.1`) scores `16-bit` (default 0). The
  result line shows "24-bit". The bonus is small on purpose: a 24-bit
  ALAC still ranks below a 16-bit FLAC. Set both to 0 for no
  preference, or raise `16-bit` to prefer the smaller CD-quality files.
  A bare "24" in a title counts for nothing.
- **Discographies below albums:** a title with "discography"
  (also in Russian: "дискография") or a span of at least three years
  (`1983-2016`) scores `discography_score` (default -25) and shows
  "discography" in the result line. A single album with a few seeders
  still ranks above a pack with hundreds. A search that contains the
  word "discography" is not penalised. Anthology, collection and box set
  are real album names and are not touched.
- **Preferences copy in `data/`:** it replaces the shipped file as a
  whole. If it has no `bit_depth_scores` or `discography_score`, the
  defaults above apply.
- **Nothing lossless found:** the message says "No lossless release
  found" with how many were hidden, and offers **Watch for it**. The
  watchlist then checks twice a day with the same rule, so a Music title
  waits for a lossless release.
- **Showing the hidden releases:** when releases were hidden for not
  being lossless, a second button shows them anyway: **Show hidden**
  under the "nothing found" message, and under a result list with only
  a few lossless releases. It
  replaces the message with the normal result list, ranked by score, so
  the lossless releases keep their lead (the lossy format score is
  negative) and an unknown format ranks above a lossy one. A heading says
  that releases that are not lossless are shown too. At most 25 are
  kept, and the message then says "(the best 25)".
  Only the person who searched can press it, and there is no such
  button for other categories or with `lossless_only` turned off.
- **Download best match:** a Music search with a search text has a
  button that adds the top release in one press. A release is taken when
  its title holds every meaningful word of the search ("the", "a", "of"
  and "and" do not count, accents and apostrophes are ignored), it is
  not a discography, it has seeders and it states a size of at most
  4 GiB. The first such release in the ranked list wins, so lossless
  stays ahead. If that release is already in qBittorrent the button says
  so and adds nothing, instead of taking a worse one. If none passes it
  says why and the dropdown stays. Only the person who searched can press
  it. The same rules choose releases for the music discovery.
- **Already downloaded:** a result whose info hash is already in
  qBittorrent starts its dropdown line with "✓ in qBittorrent". Results
  without a hash cannot be marked. If qBittorrent's list cannot be read,
  nothing is marked.
- **Turning it off:** `lossless_only` under Music in
  `config/torrent_preferences.json`; `false` offers every format again,
  ranked FLAC first. Without the key, or without a Music section at all,
  it is on. A copy of the file in `data/` replaces the shipped one.

Size to expect: a CD-quality FLAC album is roughly 250 to 400 MB, a
hi-res 24-bit/96 kHz one 1 GB or more, and a discography several GB. The
size is shown for every result.

### Music discovery

Needs the `music` module (`LISTENBRAINZ_USER` and `LISTENBRAINZ_TOKEN`, a
free token from your ListenBrainz settings) and the torrents module with
Jackett. It gives you new music without asking for it:

1. The artists you played most (ListenBrainz, the top ten that it has an
   artist id for) are the seeds. They come from the statistics of this
   year, else this month, this week, the last quarter or all time, the
   first that has artists, and from your latest 200 listens when ListenBrainz
   has no statistics for you yet (a new account). The finished periods
   (week, month, quarter, year) are empty until one has ended.
2. Each seed's similar artists (ListenBrainz Labs, asked for three seeds at
   a time) are the candidates,
   scored by how similar they are and how much you play the seed. Artists
   already anywhere in your ListenBrainz history (the statistics and the
   latest 1000 listens), and artists picked before, are left out, so every
   pick is new to you.
3. For a candidate the studio albums listened to most on ListenBrainz are
   searched as `/torrent search` does for Music, lossless first, with the
   exact query only: the broader queries that a search with no result falls
   back to cannot find a title that holds every word of the artist and the
   album, and each search takes about as long as your slowest indexer.
   Live, greatest hits, remix, tribute and other compilation albums are
   not looked for, nor is an album whose name has no letter or digit (such
   as "?"), because no release can be told from the artist's others by name, and neither is an album already in the primary
   Jellyfin library (matched by artist and album name, whether or not
   you ever played it). A release naming another edition, such as
   "Deluxe" or "Expanded", is not counted as the album you own.
4. A release is only taken when its name holds the artist and the album,
   it is not a discography, someone is seeding it and it states a size
   within `MUSIC_DISCOVERY_MAX_ALBUM_GB` (default 2). It goes into
   qBittorrent in the Music category and is reported like any other
   download. A release that Jackett gives only as a download URL (1337x and
   others) is turned into a magnet link first, as the search does when you
   pick it; the GameVault auto-download does the same.

```text
MUSIC_DISCOVERY=dry            # dry (default), true or false
MUSIC_DISCOVERY_WEEKLY_ALBUMS=5
MUSIC_DISCOVERY_WEEKLY_GB=10
MUSIC_DISCOVERY_MAX_ALBUM_GB=2
LISTENBRAINZ_SIMILAR_ALGORITHM=   # optional, the similarity dataset
```

`dry` is the default: once a week the bot posts "Music Picks (preview,
nothing downloaded)" with what it would download and adds nothing, so you
can see the taste before it spends disk space. `true` downloads, at most
two albums per day and within the weekly limits of albums and size; each
run that adds something posts "New Music Picked" with the release and the
artists you play that it is based on. A weekly limit that is reached ends
the run quietly; an artist for which no matching release is found is not
tried again for 30 days; a torrent already in qBittorrent is not added
twice. If ListenBrainz does not answer the run is tried again in an hour.
ListenBrainz sometimes answers a request with a web page (a browser check)
or with a gateway error (HTTP 502, 503 or 504) instead of data, and answers
the same request normally a moment later. The bot tries such a request
three times, after 5 and 20 seconds, and the log names the call that got
the page or the error.

Each run writes one line to the log with how long it took, split into
reading ListenBrainz and searching (`Run took 52 s: 20 s reading
ListenBrainz (8 candidates), 32 s searching and adding.`).

`/music run` and `/music mixes` take a while (a minute or more when new
artists are searched), so their reply shows the step they are on ("Reading
your latest listens from ListenBrainz…", "Building Daily Mix - Similar (2 of
3)…", "Looking for a release of Artist — Album…") and is replaced by the
result when they finish. A step shorter than a second is not shown.

**Background downloads.** The albums the music jobs add by themselves
(the discovery and the mix downloads) are a background job: with
`MUSIC_QUIET_DOWNLOADS=true` (the default) qBittorrent's "Torrent Started"
and "Torrent Completed" messages are not posted for them and "Now in
Jellyfin" does not ping you. "New Music Picked" says what was added and "Now
in Jellyfin" says when it can be played; an error or a stalled download is
still reported. `false` gives the same messages as for a download you added
yourself. A torrent is marked when the bot adds it, so torrents added before
this setting existed keep their messages.

**Rotation.** With `MUSIC_ROTATE_DAYS` (14 to 365; 0, the default, is off)
an album the music jobs downloaded is deleted after that many days, unless
it is a keeper. It is one when `JELLYFIN_1_USER` likes the album or any
song of it (the heart in Jellyfin and in the apps that use it), or after
`/music keep`. One liked song keeps the whole album, because an album is one
torrent. Once a day, from noon, the bot announces what leaves in three days
and deletes what was announced and is still not a keeper; an album is never
deleted without that message.

- Only albums the music jobs downloaded, in the category Music and
  complete. What you added yourself is never touched.
- qBittorrent deletes the files, so the bot needs no access to the music
  folder. Files Jellyfin added to the folder (lyrics, covers) can stay.
- If qBittorrent or Jellyfin cannot be read, or the album is not found in
  Jellyfin, nothing is deleted.
- An album whose torrent was removed or moved to another category stays for
  good. `/torrent cleanup` and its weekly suggestion leave out the albums
  that will be deleted later, since removing the torrent would keep the files.
- `/music picks` shows when each album leaves, `/music kept` what you like.
  A deleted album is not downloaded again.

`/music picks` shows the recent picks and what is left of the week;
`/music run` (administrators) picks now, in the current mode. What the
discovery reads of your listening is only the artist names, ids and play
counts of your ListenBrainz statistics and latest listens. Your listening reaches ListenBrainz
through a scrobbler such as Pano Scrobbler, which can submit to it; an
account with no listens gives no picks. An artist ListenBrainz has no
artist id for cannot be a seed, and the dataset name for similar artists
is ListenBrainz's own: if every run ends with "No new artists", set
`LISTENBRAINZ_SIMILAR_ALGORITHM`.

### Daily mixes in Jellyfin

Needs the `music` module (`LISTENBRAINZ_USER`, `LISTENBRAINZ_TOKEN`), the
`jellyfin` module and `JELLYFIN_1_USER`, the Jellyfin user the playlists
belong to. Once a night (`MUSIC_PLAYLISTS_HOUR`, default 4, in the
container's time) the bot refills three playlists in the music library of
Jellyfin server 1:

- **Daily Mix - Your Artists:** your most played artists of the latest 200
  listens on ListenBrainz that you own.
- **Daily Mix - Similar:** artists similar to your top five (ListenBrainz
  Labs, as in the discovery) that you own, best match first.
- **Daily Mix - Rediscover:** artists you played most over the years but
  not lately, in a different order each night.

Listening that never reaches ListenBrainz counts too: Jellyfin keeps a play
count per track for `JELLYFIN_1_USER`. ListenBrainz's artists come first.
Artists only Jellyfin has plays of then fill the places that are left, up to
15 artists per mix: those played in the last 30 days in "Your Artists", and
those played before that but not since in "Rediscover". The two counts are
never added up, because one play can be in both. An artist from Jellyfin can
only lead to similar artists when Jellyfin has its MusicBrainz id. When
ListenBrainz does not answer, the mixes stay as they were and the run is
tried again in an hour.

Tracks come only from the library: an artist is found by its MusicBrainz id
when Jellyfin has one, otherwise by its name (case, accents and punctuation
ignored). The artists add one random track each in turn, tracks that were
not in the mix the night before first, until the mix has
`MUSIC_PLAYLISTS_SIZE` tracks (default 30, 10 to 100). An artist with few
tracks leaves the places to the others, up to ten tracks of one artist, so a
mix only falls short when all its artists together have too few. A mix with
fewer than five tracks is left as it was.

The playlists are created the first time and refilled after, so a playlist
pinned in Symfonium or Feishin stays. The new tracks are on top; tracks that
were in the mix the night before only return when the artists have too few
others, and then come last. The new tracks go in before the old ones come
out, so the list is never empty; a refill that fails halfway is done again
an hour later. Jellyfin makes a playlist's cover once and keeps it, so the
bot removes it after each refill and has it made again; a cover you set on
one of these playlists yourself is replaced. If the stored playlist is gone,
the bot looks for the user's playlist with that name before it makes another. It changes nothing
but these three playlists, and a playlist of someone else with the same name
is never touched. Nothing is posted when a night goes well; a night that
fails (ListenBrainz or Jellyfin does not answer, a playlist cannot be
written) is tried again in an hour. `/music mixes` (administrators) rebuilds
them now and lists what each got.

**Daily Jams.** In the same run the bot copies the newest "Daily Jams"
playlist that ListenBrainz made for you into a Jellyfin playlist called
**Daily Jams**, in ListenBrainz's order (tracks that were in the last one
after the new ones), with the tracks you own. A track
is found by its artist (the MusicBrainz id when Jellyfin has one, else
every library artist named in the artist credit, so "A feat. B" counts for
both) and its title, with case, accents, punctuation and bracketed parts
such as "(feat. X)" or "[Remastered]" ignored. MusicBrainz ids on the
tracks themselves are not needed. Fewer than five tracks found leaves the
playlist as it was, and `/music mixes` says how many were not in your
library. ListenBrainz makes Daily Jams only once it has some listening
of yours. The weekly playlists (Weekly Jams, Weekly Exploration) are left
to the Jellyfin ListenBrainz plugin, which syncs those. Daily Jams does not
start downloads. `MUSIC_PLAYLISTS_DAILY_JAMS=false` turns it off.

```text
MUSIC_PLAYLISTS=false          # true turns the nightly run on
MUSIC_PLAYLISTS_HOUR=4
MUSIC_PLAYLISTS_SIZE=30
MUSIC_PLAYLISTS_DAILY_JAMS=true
MUSIC_PLAYLISTS_DOWNLOAD=false # true also downloads albums for artists you lack
MUSIC_PLAYLISTS_DOWNLOAD_ALBUMS=2
```

**Downloading what the mixes lack.** The mixes only hold what you own, so
artists you play on Tidal but have no music of stay out. With
`MUSIC_PLAYLISTS_DOWNLOAD=true`, once the mixes are written the bot looks
for one album of each such artist: the artists you play first, then the
similar ones, then the rediscover ones, at most
`MUSIC_PLAYLISTS_DOWNLOAD_ALBUMS` (default 2) per night. It downloads for
real even when `MUSIC_DISCOVERY=dry`: that setting only makes the weekly
discovery a preview. It runs inside the nightly mix run, so it does
nothing while `MUSIC_PLAYLISTS=false`. It is the same download as the
discovery and has the same rules: the studio albums
ListenBrainz knows, not live or compilation albums, an album already in the
Jellyfin library left out, lossless first, one album per release, within
`MUSIC_DISCOVERY_MAX_ALBUM_GB`, and the same weekly limits
(`MUSIC_DISCOVERY_WEEKLY_ALBUMS` and `_GB`, which the discovery's own
downloads count against too). An artist without a MusicBrainz id in
ListenBrainz cannot be looked up and is skipped. The download is an album,
not a single song, because torrents carry albums. Each album is announced
with "New Music Picked" and, once it is in the library, "Now in Jellyfin";
it joins the mixes from the next night. A download that fails never stops the
mixes. `/music mixes` lists the artists each mix lacks and the albums it
started.

The mixes need listening on ListenBrainz and music you own: artists you
only stream (Tidal) are not in the library and cannot be in a mix, so the
mixes grow as the library does. A new account has listens at once; the
statistics the "Rediscover" mix uses (all time) exist once ListenBrainz has
calculated them, which can take a while for a new account. Until then that
mix says "ListenBrainz has no artists for this mix yet" and the other two
are written as usual.

### Watchlist

When `/torrent search` finds nothing, or only cam releases, the message
offers **Watch for it**. Under a list of results, **Watch for a better
release** does the same and remembers the releases in that list: they
no longer count, so only a release you have not seen turns the title
up. Twice a day the bot looks again: first on every Jellyfin server,
then on Jackett with the same search and filters
as `/torrent search`. When the title turns up, the person who asked is
mentioned in the channel they searched in, with a **Show results**
button that runs the normal search.

**The title stays on the watchlist until it is downloaded.** A scan that
finds releases announces them once and remembers them, so the next scan
only says something when a release it has not seen turns up. The entry
is removed when a torrent for that title finishes downloading (whoever
added it, and also when it was added in qBittorrent itself), or when
the title is on a Jellyfin server, since it is there. `/torrent
watchlist` still removes entries by hand. Each person can watch up to 25
titles.

A finished download only counts when the whole title is the same: for
films and series the title (and the year or season, when the entry has
one) of the release name, so downloading "Heat Wave" does not remove
"Heat". For PC games the cleaned title (editions ignored: "Hades II"
removes "Hades II" but not "Hades"); for music artist and album. An
entry that is left behind by a name that does not match costs one manual
removal; one removed by mistake would be lost silently, so matching errs
on the side of keeping it.

A new release only means one that was not in the list, not that it is
good: judge it in **Show results**.

### Seeding and cleanup

`/torrent cleanup` lists finished torrents, those that reached a
seeding target first, with ratio, seeding time and size, 25 per page
with Previous and Next buttons. Torrents chosen on one page stay
chosen on the others; **Choose all ✅** chooses every torrent that
reached a target, on all pages at once (press again to clear). Remove
them with or without their files;
removing files asks for confirmation. Albums that the music rotation will
delete later are left out. Only administrators can use it,
and the reply is visible to them only.

```text
SEED_RATIO_TARGET=2     # a ratio counted as seeded enough
SEED_DAYS_TARGET=14     # or this many days of seeding
SEED_CATEGORY_RULES=PC=3:30,Movies=1:7   # other targets per category
```

`SEED_CATEGORY_RULES` gives single categories their own targets, as
`category=ratio:days`, comma separated, so PC games can seed longer than
movies. Category names are matched without regard to case, a category
without a rule keeps the two global targets, and an entry that cannot be
read (or is negative) is ignored. Each torrent is judged by its own
category's targets, and the overview and the weekly suggestion name the
rules next to the global ones.

Once a week the bot posts the torrents that reached a target in the
alert channel: how many, their total size and the list (the first
ones, when they do not all fit). **Remove these torrents (keep files)**
removes them from qBittorrent and leaves the files on disk, so the
library keeps them; **Dismiss** closes the suggestion. Only
administrators can press either, and the message then says what
happened ("Removed 5 torrents, 120.00 GiB still on disk."). The
buttons work for two days. Nothing is posted when no torrent reached
a target.

```text
CLEANUP_REMINDER=true        # false turns it off
CLEANUP_REMINDER_DAY=saturday
CLEANUP_REMINDER_HOUR=11     # container time
```

qBittorrent's own share limits (Options > BitTorrent) can stop or
remove torrents automatically; the bot only shows and removes on
request.

### Dead torrents

Downloads that are stuck for good can be removed automatically. With
`DEAD_TORRENT_DAYS` set above 0, an unfinished torrent that is stalled or
stuck on metadata, and whose progress has not grown for that many days,
is removed and "Dead Torrent Removed" is posted (the torrent, how long
it made no progress, at what percentage), mentioning the person who
added it so a better release can be searched. Any progress, another
state or leaving qBittorrent resets the timer; paused and stopped
torrents are never dead. It is **off by default**, since removing cannot
be undone.

```text
DEAD_TORRENT_DAYS=0              # 0 turns it off
DEAD_TORRENT_DELETE_FILES=true   # false keeps the partial download
```

The check runs every ten minutes and a failed removal is tried again at
the next run.

### Speed

`/torrent speed` shows the current download and upload limits. With a
choice, an administrator switches between normal speed and qBittorrent's
alternative ("slow") limits, which are set in qBittorrent under Options
> Speed. qBittorrent can also switch them on a schedule there.

### Approval

Off by default. With `REQUEST_APPROVAL=true`, a torrent that someone
without administrator permission chooses or adds is not added yet: the
message shows "Waiting for approval" with **Approve** and **Reject**
for administrators and **Cancel request** for the person who asked,
and the alert channel gets a link to it. Approved torrents are added
for the person who asked: they are mentioned when it completes and own
its controls. Administrators' own torrents are added at once. A request
nobody answers expires after a day.

### Free space

After a torrent is added, the bot compares what is left to download
with the free space qBittorrent reports, and privately warns the
requester when it does not fit. A magnet's size is only known once
qBittorrent has its metadata, so the check waits up to two minutes for
it. qBittorrent reports the free space of its default save path; a
category saved on another disk is compared against that same number.

## Monitoring

Monitors run in the background and post to the alert channel when a
state changes.

| Monitor | Watches | Interval |
|---|---|---|---|
| CPU, Memory | Sustained high usage, with separate recovery thresholds | 60 s |
| Filesystem | Usage of the host's mounted filesystems ("Disk Usage" alerts) | 60 s |
| Temperature | iDRAC temperature sensors | 60 s |
| Storage | RAID controller, virtual disks and physical drives | 60 s |
| Hardware | Power supply and fan health through iDRAC | 60 s |
| Event log | New entries in iDRAC's System Event Log | 5 min |
| WAN | Internet connectivity and public IP changes | 60 s |
| Jellyfin new content | New seasons and episodes on the other servers | Once a day |
| Subtitles | Missing movie subtitles, a few per run | Once a day |
| Transcode | Playback on your Jellyfin server being transcoded | 30 s |
| Containers | Crashed, unhealthy and restarting Docker containers, through Portainer | 60 s |
| Backup | Last successful backup older than `BACKUP_MAX_AGE_DAYS` (8) | Hourly |
| Watchlist | Titles people are waiting for | Twice a day |
| Weekly summary | Disk growth with a "full in" estimate, completed torrents, Jellyfin copies, new in Jellyfin, what was watched, what was played in GameVault, qBittorrent restarts for lost peers, alerts, container updates | Once a week |
| Seed cleanup | Suggests removing torrents that are seeded enough | Once a week |
| Heartbeat | Writes `data/heartbeat` for the watchdog script | 60 s |
| Health endpoint | Serves `GET /health` for an uptime monitor (when `HEALTH_PORT` is set) | 30 s (start) |
| Quiet hours | Posts the summary of alerts held during `QUIET_HOURS` | 60 s |
| ESXi | Datastore usage, virtual machines stopping, old snapshots, host reachable | 5 min |
| Maintenance | Posts the end of maintenance mode when its time runs out | 60 s |
| Uptime | Public services answering, TLS certificates expiring | 5 min |
| Minecraft | Players joining and leaving (optional), watched servers down | 60 s |
| GameVault | New games added to the library | 10 min |
| Music discovery | Picks new albums from your ListenBrainz listening and downloads them | 10 min (picks once a day) |
| Music rotation | Deletes downloaded albums after `MUSIC_ROTATE_DAYS` unless you like them | 15 min (runs once a day) |
| Torrent | Completed downloads | 10 s |
| Torrent health | Stalled (after `TORRENT_STALL_HOURS`, default 24), errored, stopped and resumed torrents | 10 s |
| VPN | qBittorrent using the home address, or reporting no connection | 2 min |
| No peers | qBittorrent without DHT nodes after a network drop | 2 min |
| Dead torrents | Unfinished torrents without progress for `DEAD_TORRENT_DAYS` | 10 min |
| UPS | Power outages, low battery and a battery to replace, through NUT | 30 s |
| Reboots | The message of an update run asking for a reboot | 1 min after an edit, and hourly |
| SMART | Failing disk health, bad sectors and NVMe wear (when `SMART_DEVICES` is set) | Hourly |

The container monitor alerts once when a container crashes (exits
with another code than a normal stop: 0, 137 or 143), turns unhealthy
or is being restarted by Docker, and once when it is fine again. Stops
by you, by `/container stop` or by the backup give no alert. It needs
the Portainer settings; `CONTAINER_ALERTS_IGNORE` leaves containers
out, and `CONTAINER_ALERTS=false` turns it off.

After an internet outage of at least `WAN_RECOVERY_MIN_OUTAGE` seconds
(also one too short for a "WAN Connection Lost" alert), the containers
in `WAN_RECOVERY_RESTART` are restarted through Portainer, for example
`newt`, whose Pangolin tunnel does not come back by itself. The result
is posted, and the weekly summary counts the restarts under Internet.
These containers must not be in `PORTAINER_PROTECTED`.

Filesystem and temperature alerts for the same component are at least
`ALERT_COOLDOWN` seconds apart, so a value hovering on a threshold does
not alert on every crossing. A component becoming critical is always
reported immediately.

When a Movies, Series or Music torrent completes, the bot asks the primary
Jellyfin server to scan its library, then looks for the title every
90 seconds for up to 15 minutes. When it is there (for a series: the
episode, or for a season pack any episode of that season; for Music:
an album whose artist and name are both in the torrent's name), the
requester is mentioned with "Now in Jellyfin". Title, year, season and
episode are read from the release name. If nothing turns up, nothing
is posted; that usually means the category saves outside the library,
which for Music is qBittorrent's save path for the Music category.
`JELLYFIN_REFRESH_ON_COMPLETE=false` turns this off.

Torrent notifications (completed, stalled, error) mention the person
who added the torrent through the bot. Torrents added some other way,
for example in qBittorrent itself, mention `DISCORD_USER_ID`.

The VPN monitor checks that qBittorrent (in the `qbittorrentvpn`
container) is not torrenting over the home line. qBittorrent 5.1 and
later report the external address peers see; when that equals the home
address found by the WAN monitor, "Torrents Not Behind VPN" is posted
(critical, once), and "Torrents Behind VPN Again" when it changes.
Addresses in these alerts show only the first two numbers
(`203.0.x.x`). When qBittorrent reports "disconnected" three checks in
a row (six minutes), "qBittorrent Disconnected" is posted; a failed
tunnel is the usual cause. Older qBittorrent versions do not report
their address, so only the connection is watched. `VPN_CHECK=false`
turns this off. `/torrent status` shows the result as VPN: OK, Not
behind VPN or Unknown.

The no-peers monitor covers a different failure: after a network drop
(a switch restarting, the VPN reconnecting) qBittorrent can stay dead.
Its WebUI answers and it reports "firewalled", which is normal behind a
VPN, but it has no DHT nodes and torrents sit on "downloading
metadata". When `dht_nodes` stays at 0 for `QBITTORRENT_NO_PEERS_MINUTES`
(default 10, 0 turns it off) and DHT is enabled in qBittorrent,
"qBittorrent Has No Peers" is posted once and "qBittorrent Has Peers
Again" when nodes return. Checks that cannot reach qBittorrent are not
counted as "no peers". It does not depend on `VPN_CHECK`.

A qBittorrent that does not answer at all is a different problem: behind
a VPN container (such as `qbittorrentvpn`) it is not started until the
tunnel is up, so a down tunnel makes the WebUI unreachable for as long as
it lasts, with no DHT count to look at. After
`QBITTORRENT_UNREACHABLE_MINUTES` (default 15, 0 turns it off) of failed
checks in a row, "qBittorrent Is Not Reachable" is posted once. When it
answers again, "qBittorrent Has Peers Again" (or "qBittorrent Is
Reachable Again" while it has no nodes yet) says how long it was gone.
Nothing is restarted for this: restarting a container whose VPN is down
does not help. It needs `QBITTORRENT_NO_PEERS_MINUTES` to be above 0.

With `QBITTORRENT_NO_PEERS_RESTART` set to a container name (for
example `qbittorrentvpn`) the container is also restarted through
Portainer, with the same protection as `/container restart`: the
container must not be in `PORTAINER_PROTECTED`. After a restart nothing
is counted for 10 minutes, since DHT needs time to bootstrap. At most
two restarts are made per six hours; if peers are still missing,
"qBittorrent Restart Did Not Help" is posted and nothing is restarted
until peers return. Without the setting, or without Portainer, it only
alerts.

`WAN_RECOVERY_RESTART` restarts containers within about a minute of an
outage ending (an outage needs `WAN_RECOVERY_MIN_OUTAGE`, 60 seconds by
default, to count). This monitor waits ten minutes, so it only acts when
that did not happen or did not help; adding the same container to both
is safe.

`/torrent status` shows the same signal in a Peers field: "312 DHT
nodes", "No DHT nodes" with a warning mark, or "DHT off" when DHT is
turned off in qBittorrent. The field is left out when the monitor is
turned off or this qBittorrent does not report DHT nodes. The weekly
summary has a "qBittorrent peers" line with the restarts made in the
week ("qbittorrentvpn restarted 2× after it lost all its peers"); it is
left out in a week without one.

Monitor state is kept in `data/` so a restart does not repeat alerts.

The hardware monitor reports a power supply or fan whose health
changes (Critical, Warning, back to OK), and one that iDRAC stops
listing. `/server` also shows how many power supplies and fans are OK
and how many watts the server draws, under "Hardware Health". On a
server with a single power supply that iDRAC cannot read, iDRAC
reports neither and both are left out. The system board's voltage
("power good") sensors are watched in any case, together with the
fans: a failing power supply or rail shows there. This shows what iDRAC reports:

```bash
docker exec aegis-bot python scripts/redfish_power_check.py
```

The event log monitor reads iDRAC's System Event Log (SEL) every five
minutes. The first check only records what is already there; after that
each new Critical entry is posted as critical and each new Warning
entry as a warning, with iDRAC's message, the sensor type and the time.
New entries from one check are grouped into one alert per severity
(at most ten lines, then "and N more"). Informational (OK) entries are
left out unless `IDRAC_EVENT_LOG_ALL=true`. If iDRAC has no such log
(HTTP 404), that is logged once and the monitor stops until the next
restart. The Lifecycle log is not watched.

```text
IDRAC_EVENT_LOG=true         # false turns it off
IDRAC_EVENT_LOG_ALL=false    # true: also post OK entries as info
```

The weekly summary is posted in the alert channel:

```text
WEEKLY_SUMMARY=true          # false turns it off
WEEKLY_SUMMARY_DAY=sunday
WEEKLY_SUMMARY_HOUR=10       # container time
WEEKLY_SUMMARY_NEW_CONTENT=true   # false leaves out "New in Jellyfin"
WEEKLY_SUMMARY_WATCH_STATS=true   # false leaves out "Watched this week"
WEEKLY_SUMMARY_PLAY_STATS=true    # false leaves out "Played in GameVault"
WATCHTOWER_CONTAINER=watchtower
```

**Played in GameVault.** GameVault stores one playtime total per player and
game and no history, so the bot keeps the totals at each summary and shows
the difference: the total across the games played, then the top five with
their time (and how many players, when more than one). The first summary
only records the totals and says so. A total that went down, because a
progress was reset, counts from zero. It needs the GameVault module and
only the playtime your GameVault clients report. `WEEKLY_SUMMARY_PLAY_STATS=false`
leaves the field out.

Disk growth is measured from one summary to the next, so the first
summary only shows current usage. Completed torrents and Jellyfin copies are
listed in full, with readable titles ("Inception (2010)", "Fallout —
S02E03") and their size. The summary itself is posted in a thread named
"Weekly summary 2026-12-06", under a short note in the alert channel, so
it does not push the alerts away; a list that does not fit in the summary
goes in the same thread. The bot needs "Create Public Threads" and "Send
Messages in Threads" in the alert channel for that; without them the
summary is posted in the channel itself. "🆕 New in Jellyfin" lists
the movies ("Arrival (2016)") and episodes ("Fallout — Season 2: 3
episodes", or "Fallout — S02E03" for one) added to each configured
Jellyfin server that week, by the date Jellyfin added them, with the
counts per server on its first line ("Home: 4 movies, 2 series ·
Friend: 10 movies"). A server that does not answer is named ("Friend
did not answer"). The summary also counts internet
outages (number, total and longest) confirmed by the WAN monitor.

"🍿 Watched this week" shows what was watched on the primary Jellyfin
server (`JELLYFIN_1_*`): total hours, hours for the five busiest users,
the five most watched titles (episodes counted towards their series)
and the share of plays that were transcoded. Jellyfin keeps no viewing
history itself, so this needs the **Playback Reporting** plugin
(Dashboard → Plugins → Catalog → Playback Reporting, then restart
Jellyfin). It only records plays from the moment it is installed.
Without it the field says "Needs the Playback Reporting plugin on
<server>". Music is left out, and so are users excluded in the
plugin's own settings. The bot reads the plugin's data with its SQL
query endpoint, which needs the API key in `JELLYFIN_1_API_KEY` (API
keys have administrator rights).

Further fields appear only when there is something to say: "🎞️
Transcoding" (how many playbacks made Jellyfin transcode, on which
devices and why), "🔌 Power" (UPS outages, total time on battery and the
longest), and "📦 Images with updates" (see Container management).

The last field, "Container updates", lists the containers Watchtower
updated that week, with their image and date, read from the log of the
container named `WATCHTOWER_CONTAINER` through Portainer. It needs the
Portainer settings of `/container` and shows "Not available." without
them or when that container does not exist. A container Watchtower
restarted only because a linked container was updated is marked as
such. Docker keeps the log only as long as the container exists, so
updates from before Watchtower itself was recreated are not counted.

Physical drives alert when iDRAC predicts a failure, and SSDs also when
their remaining write endurance drops to `SSD_LIFE_WARNING` percent
(default 10). Hard disks do not report this.

### Alerts stay until you have seen them

Every alert and summary in the alert channel has a **Seen** button. An alert stays,
however long you are away, until an administrator presses it; the message
is then removed. The button also works after a restart and next to an
alert's own buttons. The channel for downloads (`TORRENT_CHANNEL_ID`) has
no Seen button: its messages stay.

A problem has one message. When it is over, its alert turns into the
recovery, with how long after the alert that was and what the alert said,
and stays until you press Seen. An alert that gets worse, or repeats, is
replaced by the newer one. Changing a message notifies nobody, so after a
critical alert the bot also posts a short message with a link; Seen on
either removes both. A recovery is posted as a new message when you had
already pressed Seen on its alert. In the downloads channel an alert and
its recovery are two messages.

`/alert history [show] [search]` lists the problems of the last 60 days in
a private reply: one line each under the day it happened, with how long
until the recovery, or "still open". A warning that became critical is one
line, and the same alert several times a day is one line with a count. The
first menu switches to what is still open, one level, downloads and other
messages, or everything; the second opens an alert to read its full text.
A search looks through everything unless you choose what to show. Alerts
that were cleared with Seen, muted by maintenance or held by quiet hours
are included. Alerts from before this command existed have no text, and
their recovery is not linked to them. Administrators only.

### Test alerts, status and the health endpoint

`/alert test [level]` posts a test alert (info, warning, critical,
recovered or success) to the alert channel, so you can see that the
channel, the bot's permissions and the Fluxer mirror work. It goes
through the same path as a real alert, so maintenance mode and quiet
hours treat it the same way (the private reply says when it was not
posted and why). Administrators only.

`/status` shows the bot's own view of its health in one private reply:
its uptime and Discord latency, the modules that are on and, for the
others, which settings are missing, whether maintenance is on, the
alerts of the last 24 hours by level with the latest titles, and any
monitor that failed its last check or has not finished one for three of
its own intervals. The title says "All Good" or "Needs Attention".
Administrators only.

An uptime monitor outside the container (Uptime Kuma, for example) can
check the bot over HTTP. Set a port in `.env` and publish it in
`docker-compose.yml`:

```text
HEALTH_PORT=8099
HEALTH_HOST=0.0.0.0    # address inside the container
```

`GET /health` answers `200 {"status": "ok"}` while the bot is connected
to Discord and every monitor reports, `503` with `"degraded"` when a
monitor is failing or silent, and `503` with `"down"` when the Discord
connection is lost. The body only has counts, never names or settings,
and there is no authentication, so do not publish the port to the
internet. Empty or 0 turns it off.

### Quiet hours

`QUIET_HOURS` holds warnings, recoveries, info and success messages
(a torrent finishing, a container update) in a daily window and posts
them as one "🌙 Quiet Hours Summary" when it ends: how many, per level,
and the titles with their counts. Critical alerts and scheduled reports
such as the weekly summary still come through, and maintenance mode
takes precedence while it is on.

```text
QUIET_HOURS=23-7          # or 22:30-07:00; container time zone; empty: off
```

The window may cross midnight. A value that cannot be read, or whose
start equals its end, turns quiet hours off and says so once in the
log. Held alerts are kept in `data/quiet_hours.json`, so a restart does
not lose them, and are still counted in the weekly summary.

### UPS power

> **Untested.** The UPS module has only been run against a fake NUT
> server, never against a real UPS. Treat its alerts as unverified until
> it has seen a real outage, and tell the maintainer what you find.

The ups module reads a UPS from a NUT (Network UPS Tools) server and
alerts on power problems. It is on when `NUT_HOST` is set:

```text
NUT_HOST=192.0.2.20    # the machine running upsd
NUT_PORT=3493
NUT_UPS=ups            # the name shown by: upsc -l
```

- "Power Outage" (warning) once when the UPS runs on battery, with the
  charge, the runtime left and the load; "Power Restored" with how long
  it lasted when it is back on line power.
- "UPS Battery Low" (critical) once per outage, and "UPS Battery Needs
  Replacing" (warning) once until the UPS stops reporting it.
- "UPS Monitor Not Reachable" after three failed reads (90 seconds) in
  a row, and "Reachable Again". An unreachable NUT server is never read
  as "power is back"; an outage that ends meanwhile is reported when
  the server answers.
- The weekly summary's "Power" field gives the number of outages, the
  total time on battery and the longest.

The bot only reads the UPS (NUT's `GET VAR`, no login). It can only
report an outage while its own server is powered, so that server should
be on the UPS.

### Reboot needed after updates

An update run, for example an Ansible playbook, can report in Discord
through a webhook. When its message has a line such as "Reboot required:
web, db", the bot posts "Reboot Needed" in the alert channel. The alert
says how many servers it is about and links to the message, which has the
names. It works for a new message and for one that is edited after every
run, which Discord itself does not notify you about.

```text
REBOOT_WEBHOOK_URL=https://discord.com/api/webhooks/...
REBOOT_TEXT=Herstart nodig,Reboot required,Reboot needed
```

- The URL is that of the webhook the update run posts with: Edit Channel,
  Integrations, Webhooks, Copy Webhook URL. Keep it secret: whoever has it
  can post in that channel.
- The bot reads the messages through that URL, so it needs no message
  content intent and sees nothing else anybody writes. It does need View
  Channel and Read Message History in that channel.
- The line has to start with one of the texts in `REBOOT_TEXT`; an emoji or
  list mark in front is fine. The hosts follow a colon, with commas between.
- The message is read a minute after its last edit, when the bot starts and
  every hour. A host that was not named before gives an alert at once; the
  same hosts again after a later run, at most every 12 hours. The first
  read after you set this up gives no alert: that run can be old, and the
  reboot long done.
- A later run that no longer asks for a reboot resolves the alert. The bot
  does not see the reboot itself, and it cannot restart a host.
- After a start the log says whose messages were read and how many hosts need
  a reboot. An unexpected name there means the URL is of another webhook.
- "Update Message Not Readable" comes after three failed reads, 5 minutes
  apart.

### SMART disk health

With `SMART_DEVICES` set, the host module runs `smartctl` once an hour
on those disks:

```text
SMART_DEVICES=/dev/sda,/dev/nvme0n1
SMART_NVME_WEAR=90      # NVMe: warn at this percent of life used
```

- "Disk Health Failing" (critical) when SMART's own verdict fails, and
  "Disk Health OK Again" if it passes.
- SATA and SAS disks: "Disk Has Bad Sectors" once while pending or
  uncorrectable sectors exist, and "Disk Reallocated Sectors Increasing"
  each time the reallocated count grows. The first reading is the
  baseline, so a disk with old reallocated sectors is not reported for
  them.
- NVMe disks: "NVMe Critical Warning" for any warning flag, "NVMe Wear
  High" at the wear limit and "NVMe Media Errors Increasing".
- A disk that cannot be read three checks in a row gives one "SMART Not
  Readable" warning. A sleeping disk is skipped, not woken.

The image contains `smartctl`, but the container must be given the disks
and the capability to read them. In `docker-compose.yml`, uncomment the
`devices` and `cap_add` lines of `docker-compose.example.yml` for your
disks. An existing install must rebuild or pull the image first. Disks
behind a RAID controller (such as a PERC) are not readable this way; the
iDRAC module reports their health. Without `smartctl`, or without
access to the disks, the monitor does nothing.

### Maintenance mode

`/maintenance start` with a duration (30 minutes, 1, 2, 4, 8 or 24
hours) and an optional reason mutes warnings, recoveries, info and
success messages, for example while disks are swapped or the host is
rebooted. Critical alerts still come through, with "(during
maintenance)" in the title. Starting it posts who started it, until
when and why in the alert channel; starting it again while it is on
moves the end time and keeps what was muted so far.

When it ends, after the chosen time or with `/maintenance end`, the bot
posts one message: "Maintenance ended — N alerts muted:" with the muted
titles grouped and counted, and the number per level.
`/maintenance status` shows the same while it is on (private reply).

The state is kept in `data/maintenance.json`, so a restart does not end
maintenance. Muted alerts are still counted in the weekly summary, and
the weekly summary itself is posted during maintenance too.

### Fluxer

Alerts can also be posted to a [Fluxer](https://fluxer.app) channel.
This is alerts only: the commands, buttons and dropdowns stay on
Discord until Fluxer supports slash commands and interactions. Discord
remains the main channel.

In Fluxer, create a webhook for the channel (channel settings,
Webhooks) and put its URL in `.env`:

```text
FLUXER_WEBHOOK_URL=https://<api>/v1/webhooks/<id>/<token>
```

Every alert, recovery and weekly summary in the Discord alert channel
then also appears in Fluxer as an embed with the same title, text,
color and fields. Discord timestamps are written out in UTC
("2026-10-19 04:00 UTC"), mentions as names, and nobody is pinged
there. Lists the weekly summary puts in a Discord thread, buttons and
the Jellyfin download pickers are not mirrored.

Posting to Fluxer runs in the background with a 10-second limit, so a
slow or broken Fluxer never delays a Discord alert. Failures are
logged as `[Fluxer] Could not mirror alert`, at most once per five
minutes. Empty `FLUXER_WEBHOOK_URL` (the default) turns it off.

### ESXi

When ESXi is configured, the bot checks the host every five minutes
through its vSphere API (`https://<host>/sdk`). It alerts when a
datastore reaches `ESXI_DATASTORE_WARNING` percent used (default 85),
`ESXI_DATASTORE_CRITICAL` (default 95) or becomes inaccessible, when
a running virtual machine stops or is suspended, and when the host
does not answer three checks in a row. A datastore that is already
over a level when the bot first sees it is reported once. `/esxi` shows
the same information. Create a separate ESXi user with the read-only role for
the bot; it needs nothing more.

A virtual machine with a snapshot older than `ESXI_SNAPSHOT_DAYS`
(default 7) gets an "Old Snapshot" warning naming the snapshots and
their age, repeated once a day while it stays, and one "Snapshot
Removed" when it is gone. `0` turns this off. `/esxi` lists every VM
with snapshots ("📸 2 snapshots, oldest 12 days", then each name and
age); ⚠️ marks one over the limit.

```text
ESXI_HOST=
ESXI_USERNAME=
ESXI_PASSWORD=
ESXI_DATASTORE_WARNING=85
ESXI_DATASTORE_CRITICAL=95
# Days before a snapshot counts as old; 0 = no snapshot warnings.
ESXI_SNAPSHOT_DAYS=7
# Virtual machines not to watch, comma separated.
ESXI_IGNORE_VMS=
```

### Shutting the computer down

`/pc shutdown` turns off the computer that `/wol` wakes. The bot asks
GPTWOL, GPTWOL sends a packet to UDP port 9, and
[Sleep-on-LAN](https://github.com/SR-G/sleep-on-lan) on the computer
runs the shutdown command. The bot holds no password or key for the
computer.

GPTWOL's request is a toggle that would wake a computer that is off, so
the bot reads the state again right before sending it. Nothing answers
the packet; the bot checks the computer for up to 4 minutes and reports
"Computer Off" or "Computer Still On". Cancel removes the question at
once, and so does not answering it for a minute.

On Windows:

1. Unpack Sleep-on-LAN's `windows_amd64` folder as
   `C:\Tools\SleepOnLan` and save this next to `sol.exe` as `sol.json`:

   ```json
   {
     "Listeners": ["UDP:9"],
     "LogLevel": "INFO",
     "Commands": [
       {
         "Operation": "shutdown",
         "Command": "C:\\Windows\\System32\\shutdown.exe /s /f /t 60",
         "Default": true
       }
     ]
   }
   ```

   `/f` closes programs that would hold the shutdown up, without saving.
   `/t 60` leaves a minute to stop it with `shutdown /a`. Without this
   file Sleep-on-LAN also opens a web page on port 8009 that lets anyone
   on the network put the computer to sleep.
2. In PowerShell as administrator, allow the packet from the server only:

   ```powershell
   New-NetFirewallRule -DisplayName "Sleep-on-LAN" -Direction Inbound -Protocol UDP -LocalPort 9 -RemoteAddress <server address> -Action Allow
   ```

3. Start it with Windows, as in Sleep-on-LAN's README under "With the
   Task Scheduler". Skip its step of running `sol.exe` by hand: the
   firewall question it brings up makes a rule for every address, or
   blocks the program when it is declined.

The packet has no password. A device on the network that fakes the
server's address can shut the computer down, and nothing else.

### Public services

`UPTIME_URLS` lists the services that should be reachable from the
internet, for example the ones published through Pangolin, as full
URLs separated by commas. Every `UPTIME_INTERVAL` seconds (default
300) the bot requests each one. A service is down when it does not
answer within `UPTIME_TIMEOUT` seconds (default 15), its certificate
is not valid, or it answers with HTTP 500 or higher; a login page
answering 401 or 403, or a redirect, counts as up. After two failed
checks in a row "Service Down" is posted with the reason, and "Service
Back Up" once it answers again, with how long it was down. For https
URLs the bot also reads the certificate: "Certificate Expiring" is
posted once when fewer than `UPTIME_CERT_DAYS` days are left (default
14) and again, as critical, below three days. A renewed certificate
clears it. The requests come from the server itself, so they test the
public address through the reverse proxy.

```text
UPTIME_URLS=https://jellyfin.example.org,https://photos.example.org
UPTIME_INTERVAL=300
UPTIME_TIMEOUT=15
UPTIME_CERT_DAYS=14
```

### Minecraft

`/minecraft` and the Minecraft monitor ask Java Edition servers for
their status the way the game's server list does (Server List Ping on
the game port; nothing has to be enabled on the server). `/minecraft`
shows one line per server: 🟢 or 🔴, name, version, players online and
the maximum, the names of who is playing, and the latency.

With `MINECRAFT_JOIN_ALERTS=true` the alert channel gets "Steve joined
Survival" and "Steve left Survival". A server only sends up to 12
player names, and none when names are hidden; it then gives no join
alerts. "Minecraft Server Down" is posted only for servers named in
`MINECRAFT_WATCH`, after two checks in a row without an answer, and
"Minecraft Server Recovered" when it answers again. Servers that are
stopped on purpose should not be in that list.

```text
# name=host:port, comma separated; the port defaults to 25565.
MINECRAFT_SERVERS=Survival=mc-survival:25565,Creative=mc-creative:25565
MINECRAFT_JOIN_ALERTS=false
# Servers that alert when they stop answering, comma separated names.
MINECRAFT_WATCH=
```

The address must be reachable from inside the bot's container: the
host's address and the published port of each itzg/minecraft-server
container, or the container name when they share a Docker network.

### GameVault

[GameVault](https://gamevau.lt) is a self-hosted library for DRM-free
games. The module reads it through GameVault's REST API with the API
key of one GameVault user, sent as `X-Api-Key`. On the GameVault server
set `AUTH_API_KEY_ENABLED=true`, create a user for the bot (the Guest
role is enough to read; `/gamevault reindex` needs an Administrator) and
copy the key from that user's profile.

```text
GAMEVAULT_URL=http://gamevault-backend:8080
GAMEVAULT_API_KEY=
GAMEVAULT_INTERVAL=600
GAMEVAULT_NEW_GAMES_ALERT=true
```

The address must be reachable from inside the bot's container: the
container name when both share a Docker network, otherwise the host's
address and the published port. The bot does not touch GameVault's
files; everything goes through the API.

- `/gamevault status` shows whether the server reports healthy, its
  version and how many games it holds.
- `/gamevault search <text>` lists up to ten games whose title matches,
  with version, size and when they were added. GameVault also searches
  descriptions and file paths, so games whose title contains the text
  come first.
- `/gamevault recent` lists the ten games added last.
- `/gamevault reindex` (administrators in Discord, and the key's user must
  be an administrator in GameVault) makes the server read its games
  folder again and waits for it to finish, up to five minutes. It then
  says how many games the library holds and how many that is more or
  less than before.

The monitor looks every `GAMEVAULT_INTERVAL` seconds (default ten
minutes, at least one) at the newest 100 games and posts "New Games in
GameVault" with their titles, versions and sizes when any is newer than
the newest it has seen. The first check only remembers where the
library stands, so an existing library gives no alert, and a server that
does not answer is skipped quietly. The alert is an info message, so
quiet hours hold it. `GAMEVAULT_NEW_GAMES_ALERT=false` turns it off. A
new version file of a game GameVault already has is not announced.

**Newer versions of your games.** Off until `GAMEVAULT_UPDATE_CHECKS=true`.
Every `GAMEVAULT_UPDATE_DAYS` days (default 7) the bot searches Jackett
(the PC category, the same search as `/torrent search`) for each game it
follows and posts "Game Updates Available": the game, the version you
have, the best release (its version, size, uploader and seeders) and two
buttons per game, one to open the normal search for that game and one to
stop following it. The search it opens starts with "You have in GameVault:
..." (the version, the file names and where the date comes from) above the
releases, and does not stop at "you already have it" from the games
folder. Each release is announced once; a better one that appears
later is announced again. The message is a scheduled report, so quiet
hours do not hold it.

Which games are followed:

- the games whose play state for `GAMEVAULT_TRACK_USER` is one of
  `GAMEVAULT_TRACK_STATES` (default playing, infinite and paused, so a
  game you finished or dropped is left alone), plus
- the games you pin with `/gamevault track`, whatever their state;
- `/gamevault untrack` mutes a game and always wins;
- with no `GAMEVAULT_TRACK_USER`, only pinned games are followed.

`/gamevault tracking` lists them and why. `/gamevault updates <game>`
looks now for one game: the game is a required option with suggestions
as you type, and the answer takes up to a minute. It shows what it
searched and found even when nothing is newer, and has the same two
buttons. The followed games as a whole are only checked by the weekly
check. These commands are for administrators.

How "newer" is decided, because most packed games are named `(v1.0.0)`,
which is a placeholder and not a version:

- What you have comes from the file names and, when the game came from
  your qBittorrent, the name of that torrent: a real version
  (`v1.2.3`, `1.5.2194.8`), else a build number (`Build 20598772`, GOG's
  `(81108)`), else "no version known".
- Only like is compared with like. A version of the same kind and the
  same number of parts, or a build, that is higher than yours is an
  **update**; one that is the same or lower never counts, whatever its
  date. A date-style version (`v2026.08.20`) is never compared with a
  version, and neither are versions of another length (`1.03` against
  `1.0.20385`): those can only be "possibly newer", never an update.
  A shorter version that is not above yours when padded with zeros (`1.4`
  against `1.5.2194.8`) is ignored.
- Console releases (`[PS4]`, `Xbox`, `Switch`, `NSW` and a few more) are
  left out, since they are not the Windows game; a word of the search
  itself is never counted.
- With nothing comparable, a release published after your baseline that
  names a version or build is **possibly newer**. The baseline is the day
  the matching qBittorrent download was added, else the date of the file,
  else the day GameVault indexed it.
- A release you already have is not offered: the same info hash as a
  torrent in qBittorrent, or exactly the name of one.
- A title with a " + " ("Brotato + Abysmal Terrors", a game and its DLC)
  is searched and matched by the part before it, since releases are named
  after the game.
- A release nobody seeds is not offered. A release called `v1.0.0` is
  ignored when all you have is a placeholder.

With `GAMEVAULT_UPDATE_AUTO_DOWNLOAD=true` an **update** (never a
"possibly newer") is also added to qBittorrent in the PC category and the
message says so; torrents you already have are skipped. It is off by
default: first press the button for a while and see how accurate the
matches are.

**Repackaging a finished update.** Off until `GAMEVAULT_REPACKAGE_DIR` is
set. When a PC download finishes and it is an update (one the bot added
itself, or one that finished after the bot announced an update for a
game it follows and whose name matches that game), the bot posts "Update
Downloaded" with a **Repackage for GameVault** button (administrators).
With `GAMEVAULT_REPACKAGE_AUTO=true` it packs without the button. For a
download the bot did not recognise as an update (one you added yourself),
`/gamevault repackage <game> <torrent>` (administrators; the torrent is
suggested from the finished PC downloads; once the game is typed, only
the downloads whose name has at least half of the title's words are
listed, and all of them when none does) queues it, and the same
"Update Downloaded" message with the button follows within a minute. A
`game` that is not in GameVault is a new game: type its title (the
suggestions offer "New game: ...") and the archive is named
`<title> (<version>)` in the format most of the library uses; a title
that fits several games is refused. GameVault detects an installer set
inside the archive by itself, so no type tag is needed.
Packing:

1. It finds the download through qBittorrent's PC category: the path
   below the category's save path, under `PC_GAMES_DIR`. `PC_GAMES_DIR`
   must therefore be the folder qBittorrent saves PC downloads in.
2. It makes one archive in `GAMEVAULT_REPACKAGE_DIR`, named after the file
   GameVault already has for the game with only the version replaced:
   `Hades II (2024) (v1.0.0).7z` becomes `Hades II (2024) (v1.1.0).7z`.
   The year and tags like `(EA)` stay, so GameVault 17 files it as a new
   version of the same game. A `(W_P)` (portable) tag becomes `(W_S)`
   (setup) when the download is an installer set (a `setup*.exe`, as GOG
   ships), because GameVault would otherwise not run the installer. The version is the one in the release name,
   else its build number (`(v20598772)`), else the date of the download
   (`(v2026.11.28)`).
3. The format follows your library: `GAMEVAULT_REPACKAGE_FORMAT=auto` uses
   the format most of that game's files use (a tie prefers 7z), else the
   most used in the library, else zip. 7z, zip and tar can be made; 7z
   needs 7-Zip in the container (the Dockerfile installs `p7zip-full`; a
   container built before that falls back to zip). Files are stored, not
   compressed, unless `GAMEVAULT_REPACKAGE_COMPRESS=true`.
4. The archive is written as `name.partial`, which GameVault does not
   index, checked (every file present at its full size, and 7-Zip's own
   test for 7z) and only then renamed. There must be room for it plus
   1 GiB.
5. It waits until GameVault lists the new file (asking for one re-index
   after the first miss, which needs the key's user to be an
   administrator). Then, with `GAMEVAULT_REPACKAGE_DELETE_SOURCE=true`
   (default), it removes the torrent and its unpacked files through
   qBittorrent, so the bot needs no write access to the download folder.
   The old version stays in GameVault unless
   `GAMEVAULT_REPACKAGE_DELETE_OLD=true` (default false; `dry` deletes nothing and only
   names in the alert the files it would delete): then the bot
   deletes the lower versions of that game, once the new archive is
   listed. Only archives (7z, zip, tar) whose version is lower than the
   new one and comparable with it (the same number of parts; builds with
   builds) are deleted, only as plain files inside
   `GAMEVAULT_REPACKAGE_DIR` and `GAMEVAULT_REPACKAGE_NEW_DIR` (an older
   version in a folder the bot cannot write to is named in the message
   and kept), an emptied game folder goes with them, and GameVault is
   asked to re-index. Deleted files cannot be restored.
6. "New Version in GameVault" says it is ready; install it from the
   GameVault app. GameVault's API has no way to push an update to the
   app.

Anything that goes wrong (download not found, archive name taken, no
space, GameVault unreadable or not listing the archive) leaves the
download untouched and posts "Repackaging Failed" with a **Try again**
button, or "Repackaged, Not Listed Yet" when only the listing is missing.

**Progress.** A pack that lasts more than 15 seconds gets a "Packing for
GameVault" message in the alert channel with a bar, the size written so
far, the speed and the time left. It is edited every 20 seconds from the
size of the archive being written (with compression the bar stops at 99 %
until the archive is finished), says "Checking the archive" while the
archive is verified, and is deleted when the result is posted. A restart of
the bot ends a pack that is running (the archive is written inside the bot),
so at startup the message is edited to say so, and to say that a file ending
in `.partial` may be left in the game's folder. Such a file makes the next
attempt fail with "already exists" until it is removed. If it is complete (7z
`t` says "Everything is Ok" and the size equals the download), renaming it to
`.7z` and running `/gamevault reindex` finishes the job by hand.

**New games.** With `GAMEVAULT_REPACKAGE_NEW_DIR` set (for example
`/games/Windows`), a finished PC download that is not an update and whose
title no game in GameVault matches counts as a new game. Only downloads
that finish after the setting was first seen are looked at (the ones
already there are not packed). The title and version come from the release
name; the bot posts "New Game Downloaded" with a button, or with
`GAMEVAULT_REPACKAGE_AUTO=true` packs it by itself. The archive goes in its
own folder under the new-game folder, named like the games already
there: `Windows/<Title>/<Title> (<version>) (W_S) (<year>).7z`, in the
format most of the library uses. The folder is the title without the year;
`(W_S)` marks an installer set (a `setup*.exe`), `(W_P)` a game that runs
from its folder; the year comes from the title (the release name's, or
the one you type: `Grand Theft Auto VI (2026)`) and is left out when there
is none, and GameVault is
asked to re-index right after, which needs the key's user to be an
administrator. Then the usual removal of the download through qBittorrent
follows. `/gamevault repackage` with a title that is not in GameVault does
the same by hand; without `GAMEVAULT_REPACKAGE_NEW_DIR` it packs into
`GAMEVAULT_REPACKAGE_DIR`. Every repackage, updates included, now asks for
the re-index right after packing and not only after the first miss. This
is a second writable mount (see below).

**Metadata check.** GameVault matches a new game with its metadata
providers a while after it lists it, from the file name. For every new game
the bot packed (not for updates, which keep the metadata of the game) it
looks at what GameVault holds five minutes after the game was listed, and
posts "Check the GameVault Metadata" once when something is wrong: no
provider found a match (reported after 30 minutes, so a slow match is not
flagged), no cover image, or a title that does not resemble the one the
bot gave it ("matched as ..."). A field GameVault does not report is never
a problem. The alert only says what to correct; nothing is changed in
GameVault.

**Library audit.** `/gamevault audit` (administrators; needs
`PC_GAMES_DIR`) reads the library folders the GameVault indexes, `Windows`,
`Linux` and `_updates` inside `PC_GAMES_DIR`, down to three levels, and
reports what does not follow the naming convention
(`<Title> (v1.2.3) (W_P) (2024).7z`) or is there twice: the same game at
the same version in more than one file (also across folders), a lower
version next to a higher one (the files `GAMEVAULT_REPACKAGE_DELETE_OLD`
would remove), archives with no type tag, archives with no real version
(none, or a placeholder such as `v1.0.0`; a build or date label such as
`(v21737428)` counts as a version), left-over `.partial` files (a
pack that is running shows up here too) and empty folders. Only the
archive types GameVault reads (`.7z`, `.zip`, `.tar`, `.rar`, `.iso`) are
looked at; hidden entries, symlinks and other files are ignored. It only
reads: nothing is renamed or removed, and a long list is attached as
`library-audit.txt`.

**Versions inside the archives.** `/gamevault versions` (administrators;
needs `PC_GAMES_DIR`) takes the archives the audit lists as having no real
version in the name and reads the list of names inside each one, never the
files. A packed game keeps the folder it was downloaded in, which is usually
the release name (`Armored.Core.VI.v1.07.1-GROUP`), and a GOG setup file
carries the version too. For each archive it shows the version found, as
written, the name it came from, and the file name it would get with that
version, for you to apply by hand; the bot cannot rename in the games
folder. Archives that name no version inside, or that cannot be read
(`.7z` needs 7-Zip in the image), are listed apart. At most 60 archives are
looked at per run; run it again after renaming. A folder like
`Prodeus [FitGirl Repack]` carries no version, so those stay for you to
look up.

**Packing window.** `GAMEVAULT_REPACKAGE_WINDOW` (for example
`02:00-04:00`, in the container's time zone, so set `TZ`; empty means any
time) limits when packing starts by itself, whether from
`GAMEVAULT_REPACKAGE_AUTO` or from a queued backlog. Outside the window
the downloads simply wait and are looked at again every minute, so they
start when it opens, also after a restart of the bot. A pack that started
inside the window runs to the end, even past the closing time; a job still
queued behind it when the window closes waits for the next one. The
override is by hand: the **Repackage** button on an "Update Downloaded" or
"New Game Downloaded" message, the **Pack N games now** button of
`/gamevault backlog`, and `now: true` on `/gamevault repackage` start the
pack right away. Alerts held by `QUIET_HOURS` stay held, so with quiet
hours that cover the window the results arrive in the morning summary.

**What is left.** `/gamevault packing` (administrators; needs
`PC_GAMES_DIR`) reads the top level of the PC games folder and lists every
entry that no GameVault game matches, in groups: finished in qBittorrent
(`/gamevault backlog` packs these), only on disk without a torrent (the bot
cannot pack these: it has no write access to the games folder and nothing
to remove them through), still downloading, and add-ons that are left
alone. It also shows the packing window, whether it is open or overridden,
and, while it is closed, a button that ignores the window for six hours so
queued jobs start within a minute. A list longer than Discord allows is
attached as a text file. Only the top level is read: sizes are asked for
the listed entries only.

**Backlog.** `/gamevault backlog` (administrators; needs
`GAMEVAULT_REPACKAGE_NEW_DIR`) lists the finished PC downloads that no
game in GameVault matches, with the title and version the bot read from
each release name, their total size and whether the unpacked downloads
are removed afterwards. **Pack N games** queues them all, without the
per-game button even when `GAMEVAULT_REPACKAGE_AUTO` is off; they are
packed one at a time into `<new-game folder>/<Title>/` named like the
games already there, each with its own progress message and result. A
download that was already packed or is in GameVault is left out, so the
command can be run again after a restart to continue.

Releases that are add-ons and not games (update-only or patch releases,
hotfixes, soundtracks, artbooks, demos, crack-only releases, trainers) are
never taken as new games, neither by the automatic detection nor by the
backlog. Packing one by hand with `/gamevault repackage` still works.

**The one writable mount.** Everything above writes in a single folder:
make `GAMEVAULT_REPACKAGE_DIR` a mount of a subfolder of the games folder
(for example `<games>/_updates`, which GameVault indexes), writable on
top of the read-only `/games` (see `docker-compose.example.yml`). A
taken-over bot could then add or change files there, but not touch the
rest of the library. That is also why deleting the download goes through
qBittorrent and not through a second writable mount. The exception is
`GAMEVAULT_REPACKAGE_NEW_DIR`: packing new games into your library folder
needs a second writable mount of it, which lets a taken-over bot change
the games in that folder. Leave it empty to keep the single mount.

If a `/gamevault` command fails in a way it did not expect, it says
"Something went wrong (KeyError)" in the reply and the bot's log has the
details, instead of leaving Discord on "thinking" until it gives up with
"The application did not respond". `/gamevault updates` stops a search
that takes longer than ten minutes and says so.

The bot checks the server and the key at startup and reports a refused
key or an unreachable server once in the alert channel. The fields it
reads (title, version, size and creation time) are the ones GameVault 17
returns at the top level of every game, so the commands do not depend on
its per-version data.

### Backup

`scripts/backup.sh` runs on the server from root's cron. It packs this
project (including `.env` and `data/`) and the folders in
`BACKUP_PATHS` into one `.tar.gz`, split into parts of
`BACKUP_PART_SIZE` (256M) in a folder per backup, skipping caches, transcodes, logs,
`MediaCover` and `metadata` folders. Containers in
`BACKUP_STOP_CONTAINERS` are stopped while it packs, so their databases
are copied consistently, and started again afterwards, also when
something fails. The last `BACKUP_KEEP_LOCAL` archives stay in
`BACKUP_LOCAL_DIR` (root only, because they contain passwords); the
newest is uploaded with rclone to `BACKUP_REMOTE`, where the last
`BACKUP_KEEP_REMOTE` are kept. The result goes to the watchdog's
webhook and into the weekly summary. If only the upload fails, the
local archive is kept; the message shows rclone's first error, and the
full output of the last run is in `<BACKUP_LOCAL_DIR>/rclone.log`.
Drafts left on Proton Drive by an interrupted upload are replaced.

Folders in `BACKUP_SYNC_PATHS` (large ones that change little, such as
game worlds) are left out of the archive and mirrored instead: while
the containers are stopped they are copied to `BACKUP_MIRROR_DIR`
(only changed files after the first run), then synced to
`<BACKUP_REMOTE>/mirror/current`. The first run uploads everything,
later runs only what changed, compared by checksum because Proton
Drive cannot store modification times. Files a run replaces or deletes
are moved to `<BACKUP_REMOTE>/mirror/previous/<date>`; the last
`BACKUP_KEEP_REMOTE` of those runs are kept.

Setup on the server:

1. rclone with its Proton Drive backend, configured as root (cron runs
   as root). The backend is an unofficial beta. Check that the
   installed rclone has it with `rclone help backends`; distribution
   packages can be too old, in which case install the current release
   from rclone.org.
2. `sudo rclone config`: new remote, name `proton`, storage
   `protondrive`, then your Proton username, password and, if used,
   the 2FA code.
3. The settings in `.env`, then a test run:
   `sudo bash scripts/backup.sh`
4. Cron, `sudo crontab -e`:

   ```text
   0 4 * * 0 bash /path/to/Aegis-Bot/scripts/backup.sh
   ```

```text
# Folders to back up, separated by spaces. This project is always included.
BACKUP_PATHS=
# Extra patterns or full paths to skip, separated by spaces, e.g. */Downloads/*
BACKUP_EXCLUDE=
# Folders mirrored instead of packed: full upload once, then only changes.
BACKUP_SYNC_PATHS=
# Local copy of those folders; needs as much space as they use.
BACKUP_MIRROR_DIR=/var/backups/aegis-bot/mirror
# Containers stopped while the archive is made, separated by spaces.
BACKUP_STOP_CONTAINERS=
# Size of each archive part; a failed upload only repeats one part.
BACKUP_PART_SIZE=256M
# Local archives: where, and how many to keep.
BACKUP_LOCAL_DIR=/var/backups/aegis-bot
BACKUP_KEEP_LOCAL=4
# rclone destination; empty keeps backups locally only.
BACKUP_REMOTE=proton:Backups/server
BACKUP_KEEP_REMOTE=8
```

The bot also watches `data/backup_status.json`: when the last
successful backup is older than `BACKUP_MAX_AGE_DAYS` (default 8) it
posts "No Recent Backup", saying whether the last run failed or no run
happened (a broken cron job), and "Backup Succeeded Again" afterwards.

To restore, join the parts and unpack them at the root; the archive
holds full paths:
`cat aegis-backup-<date>/aegis-backup-<date>.tar.gz.* | sudo tar -xzf - -C /`,
or add a folder name at the end to restore only that. From Proton
Drive, first `sudo rclone copy proton:Backups/server/aegis-backup-<date> ./aegis-backup-<date>`. A mirrored folder comes back with
`sudo rclone copy --links <BACKUP_REMOTE>/mirror/current/<path> /<path>`,
or from the local mirror when the disk survived.

### When the bot itself is down

No monitor can report that the bot has stopped. `scripts/watchdog.sh`
runs on the server from cron instead. It posts to a Discord webhook
when the container is not running or the bot has not written
`data/heartbeat` for ten minutes (hung, or disconnected from Discord),
and once more when the bot is back.

1. In Discord: the alert channel's settings > Integrations > Webhooks
   > New Webhook > Copy Webhook URL.
2. Add it to `.env`:

   ```text
   WATCHDOG_WEBHOOK_URL=https://discord.com/api/webhooks/...
   ```

3. Add a cron entry with `crontab -e`, as your own user (it must be
   allowed to run `docker`; no `sudo`):

   ```text
   */5 * * * * bash /path/to/Aegis-Bot/scripts/watchdog.sh
   ```

Whether "down" was already reported is kept in
`~/.local/state/aegis-bot/watchdog_state`, because the container owns
`data/` and your user cannot write there.

The webhook URL lets anyone who has it post in that channel; keep it in
`.env` only. The script cannot report a server that is off or has no
internet, because nothing runs then to send the message.

At startup the bot checks that qBittorrent, Jackett, iDRAC, GameVault and
every Jellyfin server answer, and posts one alert naming any that do not.
That usually means they were still starting, for example after a reboot of
the server. A service that did not answer is asked again every minute for
`STARTUP_RECHECK_MINUTES` (default 30, 0 turns it off). "Services reachable
again" is posted when some answer, with how long it took and what is still
down, and "Services still not reachable" once when the time is over, after
which the check is not repeated.

Buttons stop working when the bot restarts. At startup the bot edits
the messages whose buttons were still active to say so, and marks a
Jellyfin download that was cut off as stopped. Requesting the download
again skips the files that were already copied.

## Container management

`/container` manages Docker containers through Portainer, which passes
Docker's own API through. Only the Discord users listed in
`PORTAINER_ALLOWED_USER_IDS` can use it, and every answer is private to
the person who asked.

- `list`, `info` and `logs` only read. `start` runs at once.
- `list` is paged (15 per page) with a Refresh button. Running
  containers come first. Dots show state: green healthy or running,
  yellow starting or paused, red unhealthy or exited with an error,
  white stopped. Exit codes 0, 137 and 143 count as stopped on purpose.
- `info` and every finished action show a details panel with Start,
  Restart, Stop, Logs and Refresh buttons. Buttons that do not apply
  (Start on a running container, Stop on a protected one) are disabled.
  Stop and Restart from the panel use the same confirmation.
- The details panel lists where the container can be reached. "Connect"
  has every port open on the server; with `CONTAINER_LINK_HOST` set to
  the server's address, TCP ports become links. Docker does not say what
  a port is for, so a link can lead to something that is not a web page.
  Each link also gets an Open button (at most five, while the container
  runs) that opens it in the browser; a host name without a dot gets the
  link but no button, because Discord may refuse it.
  A port open for both TCP and UDP (a torrent port, DNS) gets no link.
  "From other containers" has the `name:port` addresses for the same
  Docker network, such as the URL one app needs to reach another. It
  lists the ports the image declares or the compose file publishes.
- `stop` and `restart` ask for one confirmation.
- `kill` asks for a confirmation and then for the container name.
- `remove` asks for a confirmation, the container name and a final
  confirmation. A running container is refused, nothing is forced and
  volumes are never removed.
- Containers named in `PORTAINER_PROTECTED` cannot be stopped,
  restarted, killed or removed. The bot's own container and any
  `portainer/*` image are always protected too, because stopping them
  would cut off this control. The bot recognises its own container by
  the id in its mounts (`/proc/self/mountinfo`), which works whatever
  hostname the compose file or DockSTARTer sets; then by the hostname
  Docker gives it by default; then by the container name `aegis-bot`.
  A container renamed to something else, running with a custom hostname
  and no readable mounts, is not recognised.
- Every confirmation step expires after 30 seconds.
- The container is looked up by name again just before the action, so
  one that was recreated since it was picked is left alone.

`/bot restart` restarts the bot's own container, which `/container`
refuses on purpose. It asks for one confirmation (only the person who
ran it can press, and only users in `PORTAINER_ALLOWED_USER_IDS` may
run it), then restarts the container through Portainer. The bot is back
in about half a minute; buttons on open messages are marked as expired
when it starts. The container is restarted, not rebuilt: a changed image
still needs `scripts/rebuild.sh`. The bot finds its own container the
same three ways as for the protection above.

`/bot update <branch>` updates the bot from Discord, like `git try
<branch>` (or `git back` for `main`) on the server. The branch is a
required option, so Discord moves the cursor into it and lists the
suggestions at once, `main` first; pick one instead of typing it. It is off
until you install a host service and set `REMOTE_UPDATE=true`, because
it is the one place where the bot's container can start something on
the server. Read the threat model first.

**How it works.** The bot runs in a container and cannot run commands on
the server, and polling was ruled out, so it works from the outside in:
the bot writes a small request file in `data/`, a systemd path unit
watches that file with inotify and starts the update script at once, and
the script fetches the branch, fast-forwards to it and restarts the
container with plain `docker compose` as your own user (no `sudo`, no
password, no `ds`). It posts the start and the result through a Discord
webhook as embeds: blue when it starts, green with the code change, the
restart time and the branches when it is done, red with the reason and
the last log lines when it failed, amber when a request is refused. The
branches line shows the ones `/bot update` accepts and, as "Not merged
yet", the ones on origin that are not merged into `main`: the eight most
recently changed are named and the rest are counted ("and 3 more"). A
merged branch leaves the list by itself, so the list stays short without
anyone deleting branches on GitHub. The message is written by the
root-owned copy of the script, so run `scripts/install_update_service.sh`
again after updating the project, with the same options as the first time
(`/etc/aegis-bot/update.conf` lists them), to get a newer wording: an
installed older script still says "On origin" and lists every branch.

It is one message, not one per update: every event edits the message the
previous one left, so the channel keeps a single overview. Under the
current state it lists the last five updates (a tick, a cross or a
warning, the branch, what happened and how long ago). The id of the
message is kept in `~/.local/state/aegis-bot/update_message` and the list
in `update_history`. If the message was deleted, a new one is posted. A
webhook for a thread (`?thread_id=...`) keeps working. Edits do not ping
anyone.

**Threat model.** Assume the bot can be taken over. Then whatever the
container can write must not be able to run code on the host. Three
things make sure of it:

- The script that runs is a root-owned copy in `/usr/local/lib/aegis-bot/`,
  and its settings (project path, compose folder, webhook, allowed
  branches, cooldown) are in the root-owned `/etc/aegis-bot/update.conf`,
  read as plain lines and never executed. Nothing is read from the
  project folder except `data/update_request`, not even `.env`. Updating
  the project does not update the script: run the installer again.
- The request must be a regular file of at most 1 KiB (a symlink or a
  FIFO is ignored without being opened) with a branch from the
  allowlist (`main` by default), a recent time and an id not handled
  before. At most one update runs per cooldown (5 minutes by default) and
  one at a time. Nothing in the request is run as a command.
- **Before every update the script asks Docker which mounts the bot's
  container has, and refuses** if the container can write to the project
  folder, to a folder above it or to a folder inside it other than
  `data/`; can reach the Docker socket through a mount of `/` or `/run`
  (a read-only mount does not stop a program from connecting to a
  socket); or is privileged or shares the host's process namespace. The
  hooks and settings git would otherwise run on the host live in the
  project folder, and the read-only mount is what keeps the container
  from planting them. The installer runs the same check and does not
  switch the unit on while it fails.

**What this means for your compose file.** Mount the project read-only
and only `data/` writable (the bot writes nothing else in the project;
Jellyfin media folders are separate mounts):

```yaml
volumes:
  - /path/to/Aegis-Bot:/app:ro
  - /path/to/Aegis-Bot/data:/app/data
```

and do not mount `/` (the compose example's `/:/host:ro` for the disk
monitor reaches `/run/docker.sock`, which is root on the host for
anything that can talk to it; mount only the folders you need, for
example `/mnt` and `/boot`). To check what your container has:

```bash
docker inspect aegis-bot --format '{{range .Mounts}}{{.Source}} -> {{.Destination}} rw={{.RW}}{{"\n"}}{{end}}'
```

```bash
bash /usr/local/lib/aegis-bot/update_host.sh --check-mounts
```

(the second after the installer has run; it prints every problem).

**Setup, once, on the server.** First look at the project folder, since
the installer copies code from it as root: `git status` is clean,
`git diff origin/main --stat` shows nothing, `ls .git/hooks` has only
`.sample` files and `git config --local --list` has nothing unexpected.
Then:

```bash
bash scripts/install_update_service.sh --compose-dir /home/you/.docker/compose --webhook https://discord.com/api/webhooks/... --branches main
```

It asks for your sudo password once. `--compose-dir` is DockSTARTer's
compose folder (the one in your rebuild log, `docker compose
--project-directory ...`); leave it out to run `docker compose` in the
project folder. `--branches` lists what `/bot update` may switch to,
comma separated. An entry is a branch name or a pattern with `*`, which
matches any text including `/`: `--branches 'main,feature/*,fix/*'`
allows `main` and every branch under `feature/` and `fix/`, so a new
branch needs no reinstall. Every entry must start with a letter or a
digit, so a bare `*` is refused. Keep the patterns narrow: the bot can
only ask for a branch that matches, and an update only fast-forwards,
but any branch on origin that matches can be deployed.

The installer also writes the list to `data/update_branches`. The branch
field of `/bot update` suggests the plain names in it plus the branches
on origin that match a pattern. For a repository on github.com the bot
asks GitHub's public API for the branches (no key; only the repository
name is sent) and keeps the answer for five minutes. When the answer is
older, the first suggestion waits up to two seconds for a fresh one
(Discord allows three), so opening the field after a pause already shows
a branch pushed a minute ago, without a fetch on the server. A slow
GitHub does not hold the reply: the refresh finishes in the background
for the next one. A failed lookup is logged as a warning and the last
answer is kept. The plain names in the list come first, then the matching
branches with the most recent activity (a push, a new branch, a merge)
first, leaving out the ones already merged into `main`: a merged
branch's head is one of `main`'s last 100 commits, which one more call
returns, so the three calls of a refresh (branches, activity, commits)
settle every branch at once. The answer is kept for five minutes, a
refused call keeps the last one (and hides nothing the first time), and
a branch older than those 100 commits is simply listed. A plain name in the list always stays, and a
merged branch can still be typed. A second API call, to the repository's activity feed, supplies the
dates; branches older than its last 100 events are listed after the
dated ones, by name. Without GitHub, or when the lookup fails, it falls
back to the project's own git files, which the host script refreshes with
every update, listed by name. Typing a branch name always works.
The bot only reads that file to make suggestions; the host script checks
its own root-owned list. Run the installer again after changing
`--branches`. `--print` shows the units, `--uninstall` removes everything.
Then set `REMOTE_UPDATE=true` in `.env` and restart the bot.

The command is for the users in `PORTAINER_ALLOWED_USER_IDS` and asks for
a confirmation. The "update requested" reply is deleted again after eight
seconds, before the restart; the result lives in the webhook message. A
server with uncommitted changes, or a branch that cannot be
fast-forwarded, is reported and left alone. The log is
`~/.local/state/aegis-bot/update.log`.

**What it does not do or cover.** It does not rebuild the image (changes
to the Dockerfile or `requirements.txt` still need `scripts/rebuild.sh`
by hand) and it does not regenerate DockSTARTer's merged compose file.
It does not make the container safe by itself: the Portainer API key
the bot holds can still control containers (an administrator's key can
create privileged ones, so use a key with limited rights and check
Portainer's settings for bind mounts and privileged mode), the
`SYS_ADMIN` capability the SMART setup asks for weakens isolation, and
a writable media folder that contains the project would defeat the
read-only mount (the script refuses that too). The same read-only mount
also protects `scripts/watchdog.sh`, `backup.sh` and `rebuild.sh`, which
run on the host from the same folder.

The weekly summary's "📦 Images with updates" lists the running
containers whose image has a newer version in its registry, for example
"`jellyfin/jellyfin:latest` (jellyfin)". For each distinct image the bot
asks the Docker daemon, through Portainer, which digest the registry has
for its name and tag, and compares it with the digests the image was
pulled as. This works with Portainer Community Edition and needs no
registry login from the bot. Images built on the server, pinned by
digest, or whose registry does not answer are skipped and counted
("3 could not be compared"). `WEEKLY_SUMMARY_IMAGE_UPDATES=false` turns
the field off.
