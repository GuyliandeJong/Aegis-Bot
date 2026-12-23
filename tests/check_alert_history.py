"""/alert history: one row per problem and day, filters, search, old entries, dropped problems, opening an alert, pages, and Discord's limits, in a private reply."""
import asyncio
import logging
import os
import sys
import time
import types

os.environ["TZ"] = "UTC"; time.tzset()
logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, ALERT_COOLDOWN=0); sys.modules["config.settings"] = c

import core.activity_log as AL
from core import maintenance, open_alerts
from core.notification_service import NotificationService
from modules.general import alert_history as H
from modules.general.commands.alert import SHOW, AlertCog
import isolate  # state files go to a temporary folder

CLOCK = [1_797_000_000]
AL.time = types.SimpleNamespace(time=lambda: CLOCK[0]); H.time = AL.time


class Channel:
    id = 10
    async def send(self, **k): return types.SimpleNamespace(id=1)


class Interaction:
    def __init__(self):
        self.user = types.SimpleNamespace(id=42, display_name="x", display_avatar=types.SimpleNamespace(url="https://x.example/a.png")); self.sent = []
        self.response = types.SimpleNamespace(send_message=self._keep, edit_message=self._keep)
    async def _keep(self, **k): self.sent.append(k); k["view"].to_components()
    async def edit_original_response(self, **k): self.sent.append(k)


def titles(*a): return [(r["title"], r["times"], H.status(r)) for r in H.rows(*a)]
def items(view): return [(getattr(i, "label", None) or [o.label for o in i.options]) if not i.disabled else f"({i.label})" for i in view.children]


async def main():
    service = NotificationService(types.SimpleNamespace(get_channel=lambda cid: Channel()))
    AL.record("alert", level="warning", title="⚠️ Torrent Stalled"); CLOCK[0] += 86400
    AL.record("alert", level="success", title="✅ Torrent Completed"); CLOCK[0] += 10
    await service.warning("Usage High", "CPU is high.\n\n**Current Usage**\n91%", problem="usage", fields=[("Host", "nas", True)]); CLOCK[0] += 60
    await service.critical("Usage Critical", "CPU is very high.", problem="usage"); CLOCK[0] += 60
    await service.success("Usage Normal", "Fine again.", resolves="usage"); CLOCK[0] += 60
    for _ in range(3):
        await service.warning("Warm", "x", problem="warm"); CLOCK[0] += 60; await service.recovered("Cool", "y", resolves="warm"); CLOCK[0] += 60
    await service.critical("Disk", "Failing.", problem="disk"); CLOCK[0] += 60
    maintenance.start(60, "", "1"); await service.info("Muted", "During maintenance."); maintenance.end()
    AL.record("wan_outage", seconds=5)
    print("problems, as shown:"); print(H.describe(H.rows(), 0))
    for show in ("open", "critical", "warning", "other"): print(f"{show}:", titles(show))
    print("all:", len(titles("all")), "| search 'NAS':", titles("all", " NAS "), "| in a recovery:", titles("all", "fine again"), "| nothing:", H.describe(H.rows("all", "zzz"), 0))
    print("opened:"); print(H.detail(H.rows("all", "nas")[0]))

    AL._load().clear(); await service.warning("Startup", "Monday.", problem="startup"); CLOCK[0] += 86400; open_alerts.drop("startup"); open_alerts.drop("startup")
    await service.warning("Startup", "Tuesday.", problem="startup"); CLOCK[0] += 60; await service.success("Reachable", "All.", resolves="startup")
    print("no recovery came for the first:", titles(), "| dropped once:", len(AL.since(0, "alert_dropped")))

    AL._load().clear(); open_alerts._load()["problems"].clear()
    for n in range(30): await service.critical(f"Alert {n} " + "t" * 150, "word " * 390); CLOCK[0] += 1
    for _ in range(5): await service.warning("Again", "word " * 390)
    cog = AlertCog(service.bot); i = Interaction(); await cog.history.callback(cog, i); first = i.sent[0]; view = first["view"]
    def now(label): e = i.sent[-1]["embed"]; print(f"{label}: {e.title[:60]} | {e.footer.text} | {[x if isinstance(x, str) else len(x) for x in items(view)]} | within limits: {len(e) <= 6000 and len(e.description) <= 4096}")
    print("private:", first["ephemeral"], "| choices:", [s.value for s in SHOW]); now("first")
    async def click(label): await next(b for b in view.children if getattr(b, "label", "") == label).callback(i)
    async def pick(select, value): select._values = [value]; await select.callback(i)
    await click("Older"); now("older"); await click("Older"); now("last")
    await pick(view.picker, "1"); now("opened"); await click("Back to the list"); now("back")
    await pick(view.filter, "warning"); now("warnings"); await pick(view.picker, "0"); print("five long ones:", i.sent[-1]["embed"].description.splitlines()[-1]); await click("Back to the list")
    await pick(view.filter, "open"); now("open")
    await view.on_timeout(); print("timed out:", i.sent[-1]); view.stop()
    i = Interaction(); await cog.history.callback(cog, i, None, " alert 3 "); view = i.sent[0]["view"]; now("search")
    view.stop()


asyncio.run(main())
