"""
What was played in GameVault this week, for the weekly summary.

GameVault keeps one total per player and game (Progress.minutes_played,
in minutes; it only goes up, GameVault refuses a lower value) and no
history. So the bot remembers the totals at each summary and the week's
playtime is the difference to the totals now. The first summary only
records them.
"""

import os

from modules.gamevault.gamevault_service import GameVaultService, game_summary
from utils.formatting import format_compact_duration

# Games listed; the rest is counted.
TOP = 5


def enabled() -> bool:
    value = os.getenv("WEEKLY_SUMMARY_PLAY_STATS", "true")
    return value.strip().lower() not in {"0", "false", "no", "off"}


def key(row: dict) -> str:
    return f"{row['user']}|{row['game_id']}"


def snapshot(rows: list[dict]) -> dict[str, int]:
    """The totals now, by player and game; rows without a game are left out."""
    return {key(row): int(row["minutes"]) for row in rows if row.get("game_id") is not None}


def played(previous: dict[str, int], rows: list[dict]) -> dict:
    """
    {game_id: {"minutes", "players"}} for what was played since `previous`.
    A total lower than before means the progress was reset, so what is
    there now counts. A game with no new minutes is left out.
    """
    games: dict = {}

    for row in rows:
        if row.get("game_id") is None:
            continue

        now = int(row["minutes"])
        before = int(previous.get(key(row), 0))
        delta = now - before if now >= before else now

        if delta <= 0:
            continue

        game = games.setdefault(row["game_id"], {"minutes": 0, "players": set()})
        game["minutes"] += delta
        game["players"].add(row["user"])

    return games


def summarize(games: dict, titles: dict) -> str:
    """The field text: the total, then the most played games."""
    if not games:
        return "Nothing played."

    ranked = sorted(games.items(), key=lambda item: (-item[1]["minutes"], str(titles.get(item[0], ""))))
    total = sum(game["minutes"] for game in games.values())
    players = set().union(*(game["players"] for game in games.values()))
    head = f"{format_compact_duration(total * 60)} across {len(games)} game{'s' if len(games) != 1 else ''}"

    if len(players) > 1:
        head += f" · {len(players)} players"

    lines = [head]

    for game_id, game in ranked[:TOP]:
        line = f"• {titles.get(game_id) or 'Unknown game'} — {format_compact_duration(game['minutes'] * 60)}"

        if len(game["players"]) > 1:
            line += f" ({len(game['players'])} players)"

        lines.append(line)

    if len(ranked) > TOP:
        lines.append(f"…and {len(ranked) - TOP} more")

    return "\n".join(lines)


async def field(previous: dict | None) -> tuple[str, dict]:
    """
    (the field text, the totals to remember). Without `previous` this is the
    first week: the totals are recorded and no playtime is shown yet.
    """
    service = GameVaultService()
    rows = await service.progresses()
    now = snapshot(rows)

    if previous is None:
        return "Playtime is shown from next week on.", now

    titles = {game["id"]: game["title"] for game in map(game_summary, await service.library())}

    return summarize(played(previous, rows), titles), now
