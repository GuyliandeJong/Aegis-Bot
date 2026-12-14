"""Playtime in the weekly summary: GameVault keeps only a total per player and game, so the week is the difference to the totals at the previous summary (the first summary only records them), a reset total counts as new, several players of one game are counted once in the game, the top games are listed with the rest counted, the field follows the module and its setting, an unreachable GameVault says so and keeps the old totals, and the minutes are read from GameVault's progress list."""
import asyncio
import logging
import os
import sys
import types

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("GAMEVAULT_", "WEEKLY_"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
os.environ.update(GAMEVAULT_URL="http://gamevault.example.test", GAMEVAULT_API_KEY="k")

from modules.gamevault import play_stats as P
from modules.gamevault.gamevault_service import GameVaultError, GameVaultService
import modules.general.weekly_summary_monitor as WS
import isolate  # state files go to a temporary folder

WS.WeeklySummaryMonitor.STATE_FILE = isolate.DATA / "weekly.json"
TITLES = {1: "Hades II", 2: "Balatro", 3: "Cairn", 4: "Stoneshard", 5: "Prodeus", 6: "Dusk", 7: "Deadlink"}


def row(user, game, minutes): return {"user": user, "game_id": game, "state": "PLAYING", "minutes": minutes}


class FakeGV:
    rows = []
    fail = False
    asked = []
    def __init__(self): pass
    @property
    def configured(self): return bool(os.getenv("GAMEVAULT_URL") and os.getenv("GAMEVAULT_API_KEY"))
    async def progresses(self):
        FakeGV.asked.append("progresses")
        if FakeGV.fail: raise GameVaultError("GameVault did not answer.")
        return FakeGV.rows
    async def library(self):
        FakeGV.asked.append("library")
        return [{"id": i, "title": t, "version": "", "size": 0, "created_at": None} for i, t in TITLES.items()]


P.GameVaultService = FakeGV


def count(text): return text.count("\n") + 1


async def main():
    print("== the difference to the last summary ==")
    before = P.snapshot([row("a", 1, 300), row("a", 2, 100), row("b", 2, 50), row("a", 3, 40)])
    now = [row("a", 1, 680), row("a", 2, 125), row("b", 2, 80), row("a", 3, 40), row("a", 4, 90)]
    games = P.played(before, now)
    print("  ", {TITLES[g]: (v["minutes"], sorted(v["players"])) for g, v in sorted(games.items())})
    print("  nothing new for a game left at its total:", 3 not in games)
    print("  a total lower than before counts as new:", {TITLES[g]: v["minutes"] for g, v in P.played({"a|1": 500}, [row("a", 1, 30)]).items()})
    print("  rows without a game are left out:", P.played({}, [{"user": "a", "game_id": None, "minutes": 9}]), P.snapshot([{"user": "a", "game_id": None, "minutes": 9}]))

    print("== the field text ==")
    print("  ", P.summarize(games, TITLES).replace("\n", " / "))
    print("   nothing:", P.summarize({}, TITLES))
    many = {i: {"minutes": 10 * i, "players": {"a"}} for i in range(1, 8)}
    text = P.summarize(many, TITLES)
    print("   long:", text.splitlines()[0], "|", text.splitlines()[1], "|", text.splitlines()[-1], "| lines:", count(text))
    print("   one player:", P.summarize({1: {"minutes": 125, "players": {"a"}}}, TITLES).replace("\n", " / "))
    print("   unknown title:", P.summarize({99: {"minutes": 60, "players": {"a"}}}, TITLES).replace("\n", " / "))

    print("== the first week and the next ==")
    FakeGV.rows = [row("a", 1, 300), row("a", 2, 100)]
    text, totals = await P.field(None)
    print("   first:", text, "|", totals, "| library read:", "library" in FakeGV.asked)
    FakeGV.rows = [row("a", 1, 420), row("a", 2, 100), row("b", 5, 15)]
    text, totals = await P.field(totals)
    print("   next:", text.replace("\n", " / "), "|", totals)

    print("== in the summary ==")
    FakeGV.rows = [row("a", 1, 300)]
    mon = WS.WeeklySummaryMonitor(None)
    mon.overflow = []
    async def nothing(*a): return "x"
    for method in ("_disks", "_torrents", "_watched", "_new_in_jellyfin", "_copies", "_outages", "_power", "_no_peers", "_backup", "_transcodes", "_subtitles", "_alerts", "_container_updates", "_image_updates"):
        setattr(mon, method, nothing)
    built = await mon.build(0)
    print("   field present:", "🎮 Played in GameVault" in [n for n, _, _ in built], "| first week shown:", [v for n, v, _ in built if n.startswith("🎮")][0])
    print("   same week again:", [v for n, v, _ in await mon.build(0) if n.startswith("🎮")][0])
    FakeGV.rows = [row("a", 1, 360)]
    print("   next week:", [v for n, v, _ in await mon.build(0) if n.startswith("🎮")][0].replace("\n", " / "))
    os.environ["WEEKLY_SUMMARY_PLAY_STATS"] = "false"
    print("   turned off:", "🎮 Played in GameVault" in [n for n, _, _ in await mon.build(0)])
    del os.environ["WEEKLY_SUMMARY_PLAY_STATS"]
    mon.state["play_minutes"] = {"a|1": 100}
    FakeGV.fail = True
    print("   unreachable:", [v for n, v, _ in await mon.build(0) if n.startswith("🎮")][0], "| totals kept:", mon.state["play_minutes"])
    FakeGV.fail = False
    saved = {k: os.environ.pop(k) for k in ("GAMEVAULT_URL", "GAMEVAULT_API_KEY")}
    print("   GameVault not set up, field present:", "🎮 Played in GameVault" in [n for n, _, _ in await mon.build(0)])
    os.environ.update(saved)
    print("   field belongs to the module:", [f[0] for f in WS.WeeklySummaryMonitor.FIELDS if f[2] == "_played"])

    print("== the progress list ==")
    P.GameVaultService = GameVaultService
    class Raw(GameVaultService):
        async def _request(self, method, path, params=None, **k):
            return {"data": [
                {"user": {"username": "a"}, "game": {"id": 1}, "state": "PLAYING", "minutes_played": 125},
                {"user": {"username": "b"}, "game": {"id": 1}, "state": "COMPLETED"},
                {"user": {"username": "c"}, "game": {"id": 2}, "state": "PLAYING", "minutes_played": "x"},
                {"user": {"username": "d"}, "game": {"id": 3}, "minutes_played": -5},
                "junk",
            ]}
    print("  ", [(r["user"], r["game_id"], r["minutes"]) for r in await Raw().progresses()])


asyncio.run(main())
