"""/pc shutdown against a local fake GPTWOL: the confirmation and who may answer it, no request to a computer that is off (it would wake), the outcome read from the computer, and every message removed afterwards."""
import asyncio
import logging
import sys
import types

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
PORT = 18203
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(
    ALERT_CHANNEL_ID=10, GPTWOL_HOST="127.0.0.1", GPTWOL_PORT=PORT, GPTWOL_TIMEOUT=5, GPTWOL_TARGET_IP="10.0.0.5",
    GPTWOL_TARGET_MAC="00:00:5e:00:53:01", GPTWOL_TARGET_TEST_TYPE="arp", GPTWOL_TARGET_NAME="Gaming PC"); sys.modules["config.settings"] = c

import isolate  # state files go to a temporary folder
import modules.wol.commands.pc as P

print("defaults: confirm", P.CONFIRM_SECONDS, "| watch", P.WATCH_SECONDS, "| reply", P.cleanup.REPLY_SECONDS)
P.CHECK_SECONDS = 0.02; P.WATCH_SECONDS = 0.4; P.cleanup.REPLY_SECONDS = 0.05
STATES = []  # the next answers; the last one repeats
SENT = []


async def status(request):
    state = STATES.pop(0) if len(STATES) > 1 else STATES[0]
    return web.Response(status=500) if state == "error" else web.Response(text=state)


async def toggle(request):
    SENT.append((await request.post())["mac_address"]); return web.Response(text="ok")


class Message:
    deleted = False
    async def delete(s): s.deleted = True


class Interaction:
    def __init__(s, uid=1, message=None):
        s.user = types.SimpleNamespace(id=uid); s.shown = []; s.view = None; s.message = message or Message(); s.private = None
        s.response = types.SimpleNamespace(defer=s._defer, send_message=s._private)
        s.followup = types.SimpleNamespace(send=s._send)
    async def _defer(s, **k): pass
    async def _private(s, text, ephemeral=False): s.private = (text, ephemeral)
    async def _send(s, content=None, embed=None, view=None, wait=False):
        s.shown.append(embed.title if embed else content); s.view = view; return s.message
    async def edit_original_response(s, embed=None, view=None): s.shown.append(embed.title)


async def main():
    app = web.Application(); app.add_routes([web.get("/check_status", status), web.post("/wol_or_sol_send", toggle)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    cog = P.PC(None)
    print("administrators by default:", P.PC.pc.default_permissions.administrator)

    async def ask(*states):
        STATES[:] = states; SENT.clear()
        i = Interaction(); await P.PC.shutdown.callback(cog, i); return i

    def button(view, label): return next(b for b in view.children if b.label == label)

    try:
        for name, states in (("already off", ["asleep"]), ("status fails", ["error"])):
            i = await ask(*states); await asyncio.sleep(0.15)
            print(f"{name}: {i.shown} | asked: {i.view is not None} | sent: {SENT} | removed: {i.message.deleted}")

        i = await ask("awake")
        other = Interaction(uid=2)
        print("someone else:", await i.view.interaction_check(other), other.private)
        await button(i.view, "Cancel").callback(Interaction())
        print("cancel: sent:", SENT, "| removed:", i.message.deleted)
        i = await ask("awake"); await i.view.on_timeout()
        print("no answer: sent:", SENT, "| removed:", i.message.deleted)

        for name, states in (("turns off", ["awake", "awake", "awake", "asleep"]),
                             ("one missed answer", ["awake", "awake", "asleep", "awake"]),
                             ("stays on", ["awake"]),
                             ("off before the press", ["awake", "asleep"]),
                             ("GPTWOL fails", ["awake", "error"])):
            i = await ask(*states); press = Interaction()
            await button(i.view, "Shut down").callback(press)
            kept = not i.message.deleted
            await asyncio.sleep(0.15)
            print(f"{name}: {press.shown} | sent: {len(SENT)} | kept, then removed: {kept}, {i.message.deleted}")
    finally:
        await runner.cleanup()


asyncio.run(main())
