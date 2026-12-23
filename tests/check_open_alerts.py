"""One message per problem: a recovery changes its alert, a worse alert replaces it, a critical one is announced, and when a recovery is posted as a new message instead."""
import ast
import asyncio
import logging
import os
import sys
import types
from datetime import datetime
from pathlib import Path

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, ALERT_COOLDOWN=0); sys.modules["config.settings"] = c
os.environ.pop("QUIET_HOURS", None); os.environ["TORRENT_CHANNEL_ID"] = "20"

import core.activity_log as AL
import core.maintenance as M
import core.notification_service as NS
import core.open_alerts as OA
import core.quiet_hours as Q
import isolate  # state files go to a temporary folder

Q.STATE_FILE = isolate.DATA / "quiet_hours.json"
CLOCK = [1_797_000_000.0]
OA.time = NS.time = types.SimpleNamespace(time=lambda: CLOCK[0])
MIRROR = []
NS.add_mirror(lambda title, *a, **k: MIRROR.append(title))
FAIL = set()   # "edit", "send"


class Message:
    def __init__(self, channel, mid, content=None, embed=None): self.channel, self.id, self.content, self.embed = channel, mid, content, embed
    @property
    def jump_url(self): return f"link-{self.id}"
    async def edit(self, embed=None):
        if "edit" in FAIL or self.id not in self.channel.shown: raise RuntimeError("no such message")
        self.channel.shown[self.id].embed = embed
    async def delete(self): self.channel.shown.pop(self.id, None)


class Channel:
    def __init__(self, cid): self.id, self.shown, self.last = cid, {}, cid * 100
    async def send(self, content=None, embed=None, allowed_mentions=None, view=None):
        if "send" in FAIL: raise RuntimeError("Discord is down")
        self.last += 1; self.shown[self.last] = Message(self, self.last, content, embed); return self.shown[self.last]
    def get_partial_message(self, mid): return Message(self, mid)


CHANNELS = {10: Channel(10), 20: Channel(20)}
BOT = types.SimpleNamespace(get_channel=CHANNELS.get)


def show(label, cid=10):
    print(f"{label}:", [x.embed.title if x.embed else x.content for x in CHANNELS[cid].shown.values()])


def clear():
    for channel in CHANNELS.values(): channel.shown.clear()
    MIRROR.clear(); AL._load().clear(); OA._load()["problems"].clear(); OA._load()["pings"].clear(); FAIL.clear()


def levels(): return [e["level"] for e in AL.since(0, "alert")]


def keys():
    """Every problem in the code has a recovery with the same key, and the other way round."""
    found = {"problem": set(), "resolves": set()}
    root = Path(__file__).resolve().parent.parent
    for path in [*root.glob("modules/**/*.py"), *root.glob("core/*.py")]:
        if path.name == "notification_service.py": continue
        for node in ast.walk(ast.parse(path.read_text())):
            for keyword in node.keywords if isinstance(node, ast.Call) and any(k.arg == "title" for k in node.keywords) else []:
                if keyword.arg in found:
                    value = keyword.value.orelse if isinstance(keyword.value, ast.IfExp) else keyword.value
                    found[keyword.arg].update(ast.unparse(k) for k in (value.elts if isinstance(value, ast.Tuple) else [value]))
    print("keys in the code without a partner:", sorted(found["problem"] ^ found["resolves"]), "| any:", len(found["problem"]) > 20)


async def main():
    keys()
    alerts = NS.NotificationService(BOT); shown = CHANNELS[10].shown

    await alerts.warning("Down — a", "a fails.", problem="service:a"); await alerts.warning("Down — b", "b fails.", problem="service:b")
    CLOCK[0] += 720; await alerts.recovered("Up — a", "a answers.", resolves="service:a")
    show("recovered, the other one stays"); embed = shown[1001].embed
    print("  text:", embed.description.replace("\n", " / ")); print("  field:", embed.fields[-1].name, "|", embed.fields[-1].value.replace("\n", " / "))
    print("  mirrored:", MIRROR, "| recorded:", levels())

    clear(); await alerts.warning("Usage High", "80%", problem="usage"); CLOCK[0] += 60
    await alerts.critical("Usage Critical", "95%", problem="usage"); show("worse: replaced")
    OA._state = None; CLOCK[0] += 60   # a restart
    await alerts.warning("Usage Recovered", "85%", problem="usage"); show("better, not over")
    CLOCK[0] += 60; await alerts.success("Usage Normal", "20%", resolves="usage"); show("over, was critical")
    print("  text:", next(iter(shown.values())).embed.description.replace("\n", " / "), "| mirrored:", MIRROR, "| recorded:", levels())
    alert, ping = shown
    print("  seen on either removes both:", OA.seen(alert) == [ping], end=" "); OA.link(alert, ping); print(OA.seen(ping) == [alert], "| left:", OA._load())

    clear(); first = await alerts.warning("Down", "x", problem="p"); await first.delete(); OA.seen(first.id); CLOCK[0] += 300
    await alerts.recovered("Up", "y", resolves="p"); show("seen before the recovery"); print("  text:", list(shown.values())[0].embed.description.replace("\n", " / "), "| open:", OA.get("p"))

    clear(); await alerts.critical("Down", "x", problem="p"); FAIL.add("edit")
    await alerts.recovered("Up", "y", resolves="p"); show("changing it fails"); print("  mirrored:", MIRROR)

    clear(); first = await alerts.critical("Down", "x", problem="p"); await first.delete(); FAIL.add("send")
    try: await alerts.recovered("Up", "y", resolves="p")
    except RuntimeError as ex: print("Discord down:", ex, "| still open:", bool(OA.get("p")), "| recorded:", levels())
    FAIL.clear(); await alerts.recovered("Up", "y", resolves="p"); show("tried again")

    clear(); await alerts.recovered("Up", "y", resolves="p"); show("no alert known"); print("  text:", list(shown.values())[0].embed.description)

    clear(); await alerts.warning("No peers", "x", problem="peers"); await alerts.warning("Not reachable", "x", problem="qbt")
    await alerts.recovered("Peers again", "y", resolves=("peers", "qbt")); show("two problems over at once"); print("  open:", OA._load()["problems"])

    clear(); Q.now = lambda: datetime(2026, 12, 23, 12, 0); os.environ["QUIET_HOURS"] = "23-7"
    await alerts.warning("Warm", "x", problem="w"); await alerts.critical("Hot", "x", problem="h")
    Q.now = lambda: datetime(2026, 12, 23, 23, 30)
    await alerts.warning("Late", "x", problem="late"); show("quiet hours: held"); await alerts.recovered("Cool — warm", "y", resolves="w"); await alerts.recovered("Cool — hot", "y", resolves="h")
    show("quiet hours: changed without a message"); print("  held:", [h["title"] for h in Q._load()["muted"]])
    CLOCK[0] += 60; Q.now = lambda: datetime(2026, 12, 24, 8, 0); await alerts.recovered("Late is over", "y", resolves="late"); show("morning")
    print("  text:", list(shown.values())[-1].embed.description.replace("\n", " / ")); os.environ["QUIET_HOURS"] = ""

    clear(); await alerts.warning("Down", "x", problem="p"); M.start(60, "", "1"); await alerts.recovered("Up", "y", resolves="p"); show("maintenance"); print("  muted:", M.end().get("counts")); print("  recorded:", levels())

    clear(); torrents = alerts.routed("torrents")
    await torrents.warning("Down", "x", problem="p"); await torrents.recovered("Up", "y", resolves="p"); show("downloads channel", 20); print("  open:", OA.get("p"))


asyncio.run(main())
