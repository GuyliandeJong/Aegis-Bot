"""/alert history: alerts with their recovery, filters, search, old entries, dropped problems, pages and their buttons, in a private reply."""
import asyncio
import logging
import sys
import types

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, ALERT_COOLDOWN=0); sys.modules["config.settings"] = c

import core.activity_log as AL
from core import maintenance, open_alerts
from core.notification_service import NotificationService
from modules.general import alert_history as H
from modules.general.commands.alert import LEVELS, AlertCog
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
    async def _keep(self, **k): self.sent.append(k)
    async def edit_original_response(self, **k): self.sent.append(k)


def titles(*a): return [(e["title"], "recovered" in e) for e in H.entries(*a)]


async def main():
    service = NotificationService(types.SimpleNamespace(get_channel=lambda cid: Channel()))
    AL.record("alert", level="warning", title="From an older version"); CLOCK[0] += 10
    await service.warning("Usage High", "CPU is high.\n\n**Current Usage**\n91%", problem="usage", fields=[("Host", "nas", True)]); CLOCK[0] += 60
    await service.critical("Usage Critical", "CPU is very high.", problem="usage"); CLOCK[0] += 60
    await service.success("Usage Normal", "Fine again.", resolves="usage"); CLOCK[0] += 60
    maintenance.start(60, "", "1"); await service.info("Muted", "During maintenance."); maintenance.end()
    AL.record("wan_outage", seconds=5)
    print("newest first:", titles())
    print(H.describe(H.entries(), 0))
    print("level recovered:", titles("recovered"), "| success:", titles("success"), "| warning:", titles("warning"))
    print("search 'NAS':", titles("", " NAS "), "| 'older':", titles("", "older"), "| nothing:", H.describe(H.entries("", "zzz"), 0))

    AL._load().clear(); await service.warning("Startup", "Monday.", problem="startup"); CLOCK[0] += 86400; open_alerts.drop("startup"); open_alerts.drop("startup")
    await service.warning("Startup", "Tuesday.", problem="startup"); CLOCK[0] += 60; await service.success("Reachable", "All.", resolves="startup")
    print("no recovery came for the first:", titles(), "| dropped once:", len(AL.since(0, "alert_dropped")))

    AL._load().clear()
    for n in range(12): await service.critical(f"Alert {n} " + "t" * 150, "word " * 400); CLOCK[0] += 1
    page = H.describe(H.entries(), 0); print("longest page fits whole:", len(page) < 4096, "| alerts on it:", page.count("🔴"), "| each text cut:", page.count("…"))
    cog = AlertCog(service.bot); i = Interaction(); await cog.history.callback(cog, i, None, ""); first = i.sent[0]; view = first["view"]
    print("private:", first["ephemeral"], "|", first["embed"].title, "|", first["embed"].footer.text, "| buttons off:", [b.label for b in view.children if b.disabled])
    for button in (view.older, view.older, view.newer):
        await button.callback(i); print(" ", button.label, "->", i.sent[-1]["embed"].footer.text, "| buttons off:", [b.label for b in view.children if b.disabled])
    await view.on_timeout(); print("timed out:", i.sent[-1]); view.stop()
    i = Interaction(); await cog.history.callback(cog, i, next(l for l in LEVELS if l.value == "critical"), "alert 3 "); print("one page:", i.sent[0]["embed"].title, "|", i.sent[0]["embed"].footer.text, "| buttons:", i.sent[0].get("view"))
    print("kept for the weekly summary: level and title:", all(e["level"] and e["title"] for e in AL.since(0, "alert")))


asyncio.run(main())
