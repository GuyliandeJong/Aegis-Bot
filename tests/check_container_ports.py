"""Where a container can be reached in /container info, through a local fake Portainer: links with and without CONTAINER_LINK_HOST, UDP, loopback and address-bound ports, a stopped container, unpublished ports, host and shared networks, and a long list."""
import asyncio
import logging
import os
import sys
import types

from aiohttp import web

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
PORT = 18199
os.environ.update({"PORTAINER_URL": f"http://127.0.0.1:{PORT}", "PORTAINER_API_KEY": "k", "PORTAINER_ENDPOINT_ID": "3", "PORTAINER_ALLOWED_USER_IDS": "111"})
os.environ.pop("CONTAINER_LINK_HOST", None)

import isolate  # state files go to a temporary folder
import modules.containers.commands.container as C


def both(port):
    """Docker's two entries for a port open on every address."""
    return [{"HostIp": "0.0.0.0", "HostPort": port}, {"HostIp": "::", "HostPort": port}]


APPS = {
    "jackett-two": {"live": {"9117/tcp": both("9118")}, "exposed": ["9117/tcp"], "networks": ["compose_default"]},
    "torrents": {"live": {"6881/tcp": both("6881"), "6881/udp": both("6881"), "8060/tcp": both("8060")}, "exposed": ["6881/tcp", "6881/udp", "8060/tcp"], "networks": ["compose_default"]},
    "solver": {"live": {"8191/tcp": None}, "exposed": ["8191/tcp"], "networks": ["compose_default"]},
    "secure": {"live": {"443/tcp": both("8443"), "443/udp": both("8443")}, "exposed": ["443/tcp"], "networks": ["bridge"]},
    "local": {"live": {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}], "81/tcp": [{"HostIp": "10.0.0.7", "HostPort": "8081"}]}, "exposed": [], "networks": ["bridge"]},
    "stopped": {"state": "exited", "live": {}, "configured": {"80/tcp": [{"HostIp": "", "HostPort": "8082"}], "82/tcp": [{"HostIp": "", "HostPort": ""}]}, "exposed": ["80/tcp"], "networks": ["compose_default"]},
    "hostnet": {"live": {}, "exposed": ["8096/tcp"], "networks": ["host"], "mode": "host"},
    "shared": {"live": {}, "exposed": [], "networks": [], "mode": "container:abc"},
    "many": {"live": {f"{n}/tcp": both(str(n)) for n in range(9000, 9012)}, "exposed": [], "networks": ["bridge"]},
}


async def docker(request):
    path = request.match_info["path"]
    if path == "containers/json":
        return web.json_response([{"Id": n, "Names": [f"/{n}"], "Image": "app", "State": a.get("state", "running"), "Status": "Up"} for n, a in APPS.items()])
    name = path.split("/")[1]
    app = APPS[name]
    running = app.get("state", "running") == "running"
    return web.json_response({
        "Name": f"/{name}", "State": {"Status": app.get("state", "running"), "Running": running, "ExitCode": 0}, "RestartCount": 0,
        "Config": {"Image": "app", "ExposedPorts": {p: {} for p in app["exposed"]}},
        "HostConfig": {"NetworkMode": app.get("mode", "default"), "PortBindings": app.get("configured") or {}},
        "NetworkSettings": {"Ports": app["live"], "Networks": {n: {} for n in app["networks"]}}})


class Interaction:
    def __init__(s):
        s.user = types.SimpleNamespace(id=111, display_name="u", display_avatar=types.SimpleNamespace(url="https://cdn.example/a.png"))
        s.message = None; s.embed = None; s.view = None
        s.response = types.SimpleNamespace(is_done=lambda: True, defer=s._send, send_message=s._send, edit_message=s._send)
        s.followup = types.SimpleNamespace(send=s._send)
    async def _send(s, *a, **k):
        s.embed = k.get("embed") or s.embed; s.view = k.get("view") or s.view
        return types.SimpleNamespace(id=1, flags=types.SimpleNamespace(ephemeral=True), channel=None)
    edit_original_response = _send


async def show(cog, name):
    i = Interaction(); await cog.info.callback(cog, i, name)
    fields = {f.name: f.value for f in i.embed.fields}
    print(f"  {name}: {fields.get('Connect')!r} | inside: {fields.get('From other containers')!r}")
    print("    buttons:", [(b.label, b.url) for b in i.view.children if b.url])
    return fields


async def main():
    app = web.Application(); app.add_routes([web.get("/api/endpoints/3/docker/{path:.*}", docker)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()
    cog = C.ContainerCog()
    try:
        print("== no address set ==")
        await show(cog, "jackett-two")
        print("== address set ==")
        os.environ["CONTAINER_LINK_HOST"] = "192.168.1.10"
        for name in APPS:
            fields = await show(cog, name)
        print("  longest value fits a field:", len(fields["Connect"]) <= 1024)
        print("== a host name without a dot ==")
        os.environ["CONTAINER_LINK_HOST"] = "server"
        await show(cog, "jackett-two")
        os.environ["CONTAINER_LINK_HOST"] = "192.168.1.10"
        view = C.InfoView(111, {"name": "app", "id": "x", "image": "app", "state": "running"}, [("80", "http://192.168.1.10:80")])
        await view.on_timeout()
        print("  still usable after the panel expires:", [b.label for b in view.children if not b.disabled])
        print("== how the address may be written ==")
        for value in ("http://192.168.1.10:9000/", "server.lan", "fd00::1", "[fd00::1]", " "):
            os.environ["CONTAINER_LINK_HOST"] = value
            print(f"  {value!r} -> {C.connections.host_address()!r}")
    finally:
        await runner.cleanup()


asyncio.run(main())
