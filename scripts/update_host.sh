#!/bin/bash
# ------------------------------------------------------------
# Aegis-Bot remote update (host side)
#
# This script runs on the server, as the server's own user, when the
# bot writes data/update_request (/bot update in Discord). It does what
# `git try <branch>` does by hand: fetch, switch, fast-forward, restart
# the container, and reports through a Discord webhook.
#
# SECURITY MODEL. Treat the bot as something that can be taken over.
# Whatever the container can write must not be able to run code on the
# host, so:
#
# - This file is not run from the project folder. The installer
#   (scripts/install_update_service.sh) copies it to a root-owned
#   location, and systemd runs that copy. Updating the project does not
#   update it; run the installer again.
# - Settings come from a root-owned file (/etc/aegis-bot/update.conf),
#   parsed here and never sourced. Nothing is read from the project
#   except data/update_request.
# - The request is a regular file (no symlink, no FIFO) of at most 1 KiB,
#   read once. Every value is checked: a branch from the allowlist in
#   the settings, a recent time, an id not handled before. Nothing in it
#   is run as a command.
# - Before every update the script asks Docker which mounts the bot's
#   container has. It refuses to run if the container can write to the
#   project folder (or a folder above or inside it, except data/), can
#   reach the Docker socket through a mount of / or /run, or is
#   privileged or shares the host's process namespace. The git hooks and
#   repository settings that git would otherwise run live in the
#   project folder; the read-only mount is what keeps the container from
#   planting them. The -c options on git below are only a backstop.
# - One update per cooldown period (default 5 minutes), one at a time.
#
# The restart is plain `docker compose` as your own user: no sudo. It
# does not rebuild the image or regenerate DockSTARTer's compose file.
#
# Test hooks (never set by the systemd unit): AEGIS_UPDATE_CONF,
# AEGIS_UPDATE_TESTING (skips the root-ownership check of the settings),
# AEGIS_UPDATE_SOCKET.
#
#   update_host.sh                 handle a request, if there is one
#   update_host.sh --check-mounts  only check the container's mounts
# ------------------------------------------------------------

set -u

CONF="${AEGIS_UPDATE_CONF:-/etc/aegis-bot/update.conf}"
TESTING="${AEGIS_UPDATE_TESTING:-}"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/aegis-bot"
LOG="$STATE_DIR/update.log"
LAST="$STATE_DIR/update_last_id"
LAST_TIME="$STATE_DIR/update_last_time"
READY_TIMEOUT="${UPDATE_READY_TIMEOUT:-180}"
MAX_AGE="${UPDATE_MAX_AGE:-600}"

die() { echo "$*" >&2; exit 1; }

mkdir -p "$STATE_DIR" 2>/dev/null || die "Cannot create $STATE_DIR"

log() { printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }

# ---- settings: a root-owned file, read as plain key=value lines --------

[ -f "$CONF" ] && [ ! -L "$CONF" ] || die "No settings file $CONF (run scripts/install_update_service.sh)"

if [ -z "$TESTING" ]; then
    [ "$(stat -c %u "$CONF")" = 0 ] || die "$CONF is not owned by root"
    [ $(( 8#$(stat -c %a "$CONF") & 8#022 )) -eq 0 ] || die "$CONF is writable by others"
fi

conf() { sed -n "s/^$1=//p" "$CONF" | head -n 1 | tr -d '\r'; }

PROJECT="$(conf project)"
OWNER="$(conf owner)"
COMPOSE_DIR="$(conf compose_dir)"
WEBHOOK="$(conf webhook)"
BRANCHES="$(conf branches)"
COOLDOWN="$(conf cooldown)"
CONTAINER="$(conf container)"
CONTAINER="${CONTAINER:-aegis-bot}"
COOLDOWN="${COOLDOWN:-300}"
BRANCHES="${BRANCHES:-main}"

PATH_RE='^/[A-Za-z0-9._/-]{1,200}$'
[[ "$PROJECT" =~ $PATH_RE ]] && [[ "$PROJECT" != *..* ]] || die "Bad project path in $CONF"
[[ "$OWNER" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || die "Bad owner in $CONF"
[ -z "$COMPOSE_DIR" ] || { [[ "$COMPOSE_DIR" =~ $PATH_RE ]] && [[ "$COMPOSE_DIR" != *..* ]]; } || die "Bad compose_dir in $CONF"
[ -z "$WEBHOOK" ] || [[ "$WEBHOOK" =~ ^https://[A-Za-z0-9._~:/?#@!\$\&\(\)*+,\;=%-]{1,300}$ ]] || die "Bad webhook in $CONF"
[[ "$BRANCHES" =~ ^[A-Za-z0-9][A-Za-z0-9._/*,-]{0,300}$ ]] && [[ "$BRANCHES" != *, ]] && ! [[ "$BRANCHES" =~ ,[^A-Za-z0-9] ]] || die "Bad branches in $CONF"
[[ "$COOLDOWN" =~ ^[0-9]{1,5}$ ]] || die "Bad cooldown in $CONF"
[[ "$CONTAINER" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,60}$ ]] || die "Bad container in $CONF"

[ -z "$TESTING" ] && { [ "$(id -un)" = "$OWNER" ] || die "Runs as $(id -un), the settings say $OWNER"; }

PROJECT="$(realpath -m "$PROJECT")"

# Webhook messages are Discord embeds. Every value that is not written
# in this script is passed through clean() first, so a branch name, a
# git error or a path can never break the JSON or add formatting.

BLUE=5793266
GREEN=5763719
RED=15548997
AMBER=16705372

clean() {
    # Printable ASCII only, without quotes, backslashes or backticks.
    printf '%s' "$1" | tr -cd '\n\040-\176' | tr -d '"\\`' | cut -c1-"${2:-300}"
}

code() { printf '`%s`' "$(clean "$1" 100)"; }

MESSAGE_ID="$STATE_DIR/update_message"
HISTORY="$STATE_DIR/update_history"

record() {
    # record EMOJI BRANCH DETAIL: one line in the history shown under the
    # next message. Only the last 20 are kept.
    printf '%s|%s|%s|%s\n' "$(date +%s)" "$1" \
        "$(clean "$2" 100 | tr -d '|\n')" "$(clean "$3" 120 | tr -d '|\n')" >> "$HISTORY"
    tail -n 20 "$HISTORY" > "$HISTORY.tmp" && mv -f "$HISTORY.tmp" "$HISTORY"
}

recent() {
    # The last five updates, newest first, as a section for the message.
    [ -s "$HISTORY" ] || return 0

    local epoch emoji branch detail lines=""

    while IFS='|' read -r epoch emoji branch detail; do
        [[ "$epoch" =~ ^[0-9]{9,12}$ ]] || continue

        case "$emoji" in
            "✅"|"❌"|"⚠️") ;;
            *) continue ;;
        esac

        lines="$lines
$emoji $(code "$branch") $(clean "$detail" 120) · <t:$epoch:R>"
    done < <(tail -n 5 "$HISTORY" | tac)

    [ -n "$lines" ] && printf '\n\n🕘 **Recent updates**%s' "$lines"
    return 0
}

deliver() {
    # One message is kept as the overview: it is edited for every event.
    # A new one is posted when there is none yet or it was deleted.
    local body="$1" base query id code response

    base="${WEBHOOK%%\?*}"
    query=""
    [[ "$WEBHOOK" == *\?* ]] && query="${WEBHOOK#*\?}"
    id="$(cat "$MESSAGE_ID" 2>/dev/null)"

    if [[ "$id" =~ ^[0-9]{5,25}$ ]]; then
        code="$(curl -sS -m 15 -o /dev/null -w '%{http_code}' -X PATCH \
            -H "Content-Type: application/json" -d "$body" \
            "$base/messages/$id${query:+?$query}" 2>/dev/null)"

        [ "$code" = 404 ] || return 0
    fi

    response="$(curl -sS -m 15 -H "Content-Type: application/json" -d "$body" \
        "$base?${query:+$query&}wait=true" 2>/dev/null)" || return 0
    id="$(printf '%s' "$response" | sed -n 's/.*"id": *"\([0-9]*\)", *"channel_id".*/\1/p' | head -n 1)"

    [[ "$id" =~ ^[0-9]{5,25}$ ]] && echo "$id" > "$MESSAGE_ID"
    return 0
}

embed() {
    # embed COLOUR TITLE DESCRIPTION (the description may span lines)
    [ -n "$WEBHOOK" ] || return 0
    local description
    description="$(printf '%s%s' "$3" "$(recent)" | sed ':a;N;$!ba;s/\n/\\n/g' | cut -c1-3800)"
    deliver "{\"embeds\": [{\"title\": \"$2\", \"description\": \"$description\", \"color\": $1, \"footer\": {\"text\": \"Aegis-Bot update\"}, \"timestamp\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}], \"allowed_mentions\": {\"parse\": []}}"
}

allowed_line() {
    local name names list=""

    IFS=, read -r -a names <<< "$BRANCHES"

    for name in "${names[@]}"; do list="$list $(code "$name")"; done

    printf 'Allowed:%s' "$list"
}

# ---- what the container can reach ------------------------------------

check_mounts() {
    # Prints one line per problem and returns 1 when there is any.
    local out head line type rw src real sock found=0
    local sockets=()

    out="$(docker inspect "$CONTAINER" --format '{{.HostConfig.Privileged}} {{.HostConfig.PidMode}}{{"\n"}}{{range .Mounts}}{{.Type}} {{.RW}} {{.Source}}{{"\n"}}{{end}}' 2>/dev/null)" \
        || { echo "cannot inspect the container $CONTAINER"; return 1; }

    for sock in "${AEGIS_UPDATE_SOCKET:-/var/run/docker.sock}" /run/docker.sock; do
        sockets+=("$(realpath -m "$sock")")
    done

    head="$(printf '%s\n' "$out" | head -n 1)"

    [[ "$head" == true* ]] && { echo "the container is privileged"; found=1; }
    [[ "$head" == *" host" ]] && { echo "the container shares the host's process namespace"; found=1; }

    while read -r type rw src; do
        [ "$type" = bind ] || continue
        real="$(realpath -m "$src")"

        for sock in "${sockets[@]}"; do
            if [ "$real" = / ] || [ "$sock" = "$real" ] || [[ "$sock" == "$real"/* ]]; then
                echo "a mount of $real reaches the Docker socket"
                found=1
                break
            fi
        done

        [ "$rw" = true ] || continue

        if [ "$real" = "$PROJECT" ] || [ "$real" = / ] || [[ "$PROJECT" == "$real"/* ]]; then
            echo "the container can write to $real, which contains the project folder"
            found=1
        elif [[ "$real" == "$PROJECT"/* ]] && [ "$real" != "$PROJECT/data" ] && [[ "$real" != "$PROJECT/data/"* ]]; then
            echo "the container can write to $real inside the project folder"
            found=1
        fi
    done < <(printf '%s\n' "$out" | tail -n +2)

    return "$found"
}

if [ "${1:-}" = "--check-mounts" ]; then
    if reasons="$(check_mounts)"; then
        echo "The container's mounts are safe for remote updates."
        exit 0
    fi

    printf '%s\n' "$reasons" >&2
    exit 1
fi

# ---- the request ------------------------------------------------------

REQUEST="$PROJECT/data/update_request"

# A regular file only: a symlink or a FIFO is ignored without being opened.
{ [ -f "$REQUEST" ] && [ ! -L "$REQUEST" ]; } || exit 0
[ "$(realpath "$REQUEST")" = "$PROJECT/data/update_request" ] || exit 0
size="$(stat -c %s "$REQUEST" 2>/dev/null || echo 0)"
{ [ "$size" -gt 0 ] && [ "$size" -le 1024 ]; } || { log "ignored: request size $size"; exit 0; }

# One update at a time; a request that arrives meanwhile is dropped.
exec 9>"$STATE_DIR/update.lock"
flock -n 9 || exit 0

content="$(head -c 1024 "$REQUEST")"
field() { printf '%s\n' "$content" | sed -n "s/^$1=//p" | head -n 1 | tr -d '\r'; }

id="$(field id)"
branch="$(field branch)"
stamp="$(field time)"
by="$(field by)"
now="$(date +%s)"

# A request that is damaged, old or already handled is ignored quietly.
[[ "$id" =~ ^[A-Za-z0-9-]{8,64}$ ]] || { log "ignored: bad id"; exit 0; }
[[ "$stamp" =~ ^[0-9]{9,12}$ ]] || { log "ignored $id: bad time"; exit 0; }

if [ "$(( now - stamp ))" -gt "$MAX_AGE" ] || [ "$(( stamp - now ))" -gt 60 ]; then
    log "ignored $id: not recent"
    exit 0
fi

[ "$(cat "$LAST" 2>/dev/null)" = "$id" ] && exit 0

# Remembered before anything runs, so a failed update is not repeated.
echo "$id" > "$LAST"

mention=""
by_line=""

if [[ "$by" =~ ^[0-9]{1,25}$ ]]; then
    mention=" (requested by <@$by>)"
    by_line="Requested by <@$by>"
fi

refuse() {
    log "refused $id: $1"
    embed "$AMBER" "⚠️ Update refused" "⚠️ **Update refused**
$(clean "$1" 600).
$by_line

🌿 **Branches**
$(allowed_line)"
    record "⚠️" "$branch" "refused"
    exit 0
}

if ! [[ "$branch" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$ ]] \
    || [[ "$branch" == *..* ]] || [[ "$branch" == */ ]] \
    || [[ "$branch" == *.lock ]] || [[ "$branch" == *//* ]] \
    || [[ "$branch" == *. ]]; then
    refuse "that is not a valid branch name"
fi

branch_allowed() {
    # The settings list names and patterns; * matches any text, / included.
    # The pattern characters are checked above, so nothing else can occur.
    local pattern patterns

    IFS=, read -r -a patterns <<< "$BRANCHES"

    for pattern in "${patterns[@]}"; do
        # shellcheck disable=SC2053
        [[ "$1" == $pattern ]] && return 0
    done

    return 1
}

branch_allowed "$branch" \
    || refuse "$branch is not in the branches this server allows ($BRANCHES)"

last_time="$(cat "$LAST_TIME" 2>/dev/null || echo 0)"
[[ "$last_time" =~ ^[0-9]+$ ]] || last_time=0

if [ "$(( now - last_time ))" -lt "$COOLDOWN" ]; then
    refuse "another update started less than $(( COOLDOWN / 60 )) minutes ago"
fi

if ! problems="$(check_mounts)"; then
    refuse "the bot's container is not isolated enough: $(printf '%s' "$problems" | tr '\n' ';'). See the docs on remote updates"
fi

echo "$now" > "$LAST_TIME"

fail() {
    log "FAILED $id: $1"
    embed "$RED" "❌ Update failed" "❌ **Update to $(code "$branch") failed**
$(clean "$1" 600).
$by_line

📜 **Last log lines**
\`\`\`
$(clean "$(tail -n 4 "$LOG")" 200)
\`\`\`

🌿 **Branches**
$(allowed_line)"
    record "❌" "$branch" "$1"
    exit 0
}

log "update $id to $branch$mention"
embed "$BLUE" "🔄 Update started" "🔄 **Updating to $(code "$branch")**
$by_line
The bot restarts in a moment."

cd "$PROJECT" || fail "the project folder is missing"

# The mount check above is what keeps the container from planting hooks
# or settings in the repository; these only add a backstop.
git() { command git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"; }

before="$(git rev-parse --short HEAD 2>/dev/null)"

git fetch --prune origin >> "$LOG" 2>&1 || fail "git fetch failed"

git ls-remote --exit-code --heads origin "$branch" >> "$LOG" 2>&1 \
    || fail "there is no branch $branch on origin"

if git show-ref --verify --quiet "refs/heads/$branch"; then
    git switch "$branch" >> "$LOG" 2>&1 \
        || fail "git switch failed (uncommitted changes in the project folder?)"
else
    git switch -c "$branch" --track "origin/$branch" >> "$LOG" 2>&1 \
        || fail "git switch failed"
fi

git pull --ff-only origin "$branch" >> "$LOG" 2>&1 \
    || fail "$branch cannot be fast-forwarded"

after="$(git rev-parse --short HEAD 2>/dev/null)"

started="$(date +%s)"

if [ -n "$COMPOSE_DIR" ]; then
    docker compose --project-directory "$COMPOSE_DIR" down --remove-orphans "$CONTAINER" >> "$LOG" 2>&1 \
        || fail "docker compose down failed"
    docker compose --project-directory "$COMPOSE_DIR" up -d --remove-orphans --pull missing "$CONTAINER" >> "$LOG" 2>&1 \
        || fail "docker compose up failed"
else
    docker compose rm --stop --force "$CONTAINER" >> "$LOG" 2>&1 \
        || fail "docker compose rm failed"
    docker compose up -d "$CONTAINER" >> "$LOG" 2>&1 \
        || fail "docker compose up failed"
fi

# The bot logs this near the end of its start-up, like rebuild.sh waits for.
waited=0

while [ "$waited" -lt "$READY_TIMEOUT" ]; do
    if docker logs "$CONTAINER" 2>&1 | grep -q "Monitoring framework started"; then
        took=$(( $(date +%s) - started ))
        log "done $id: $before -> $after in ${took}s"

        if [ "$before" = "$after" ]; then
            changed="➖ Already up to date: $(code "$branch") $(code "$after")"
        else
            changed="🔄 Updated: $(code "$branch") $(code "$before") → $(code "$after")"
        fi

        # The branches on origin that are not merged into main: a merged
        # one is done and only clutters the list. Read from the
        # remote-tracking refs the fetch above refreshed (and pruned).
        # The most recently changed come first; only the first eight are
        # named, the rest are counted.
        origin="$(git for-each-ref --no-merged origin/main --sort=-committerdate --format='%(refname:strip=3)' refs/remotes/origin 2>/dev/null \
            | grep -v '^HEAD$' | grep -E '^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$')"
        others=""
        shown=0
        left=0

        for name in $origin; do
            if [ "$shown" -lt 8 ]; then
                others="$others $(code "$name")"
                shown=$(( shown + 1 ))
            else
                left=$(( left + 1 ))
            fi
        done

        [ "$left" -eq 0 ] || others="$others and $left more"

        embed "$GREEN" "✅ Update finished" "✅ **Code**
$changed

✅ **Restart**
🕐 Ready after ${took}s
$by_line

🌿 **Branches**
$(allowed_line)
Not merged yet:${others:- none}

🏁 **Update finished** — $(code "$branch") is running."

        if [ "$before" = "$after" ]; then
            record "✅" "$branch" "already up to date, ${took}s"
        else
            record "✅" "$branch" "$before to $after in ${took}s"
        fi

        exit 0
    fi

    if [ "$(docker inspect --format '{{.State.Status}}' "$CONTAINER" 2>/dev/null)" != "running" ]; then
        docker logs --tail 20 "$CONTAINER" >> "$LOG" 2>&1
        fail "the container stopped after starting; see docker logs $CONTAINER"
    fi

    sleep 2
    waited=$(( waited + 2 ))
done

docker logs --tail 20 "$CONTAINER" >> "$LOG" 2>&1
fail "the bot did not finish starting within ${READY_TIMEOUT}s"
