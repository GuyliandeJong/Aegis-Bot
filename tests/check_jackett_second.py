"""A second Jackett (JACKETT_2_*): the indexers listed for it are searched there with its own API key, the rest on the first, results merged; an indexer only on the second list is added; a failing second instance is reported per indexer; the startup check covers both; without the setting nothing changes."""
import asyncio
import logging
import os
import sys
import types

from aiohttp import web

logging.basicConfig(level=logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
PORT = 18198
for name in [k for k in os.environ if k.startswith("JACKETT_")]:
    del os.environ[name]
os.environ.update(JACKETT_URL=f"http://127.0.0.1:{PORT}/one", JACKETT_API_KEY="key-one", JACKETT_INDEXERS="rutracker,thepiratebay,1337x")

from modules.torrents import checks
from modules.torrents.jackett_service import JackettService

SEEN = []
DOWN = {"two": False}
NS = 'xmlns:torznab="http://torznab.com/schemas/2015/feed"'


def feed(title, number):
    item = (f"<item><title>{title}</title><size>1000</size><link>magnet:?xt=urn:btih:{number:040x}</link>"
            f'<torznab:attr name="seeders" value="{number}"/><torznab:attr name="infohash" value="{number:040x}"/></item>')
    return f'<?xml version="1.0"?><rss {NS}><channel>{item}</channel></rss>'


async def torznab(request):
    instance, indexer = request.match_info["instance"], request.match_info["indexer"]
    SEEN.append((instance, indexer, request.query.get("apikey"), request.query.get("t")))
    if instance == "two" and DOWN["two"]:
        return web.Response(status=500, text="FlareSolverr timed out")
    if request.query.get("t") == "caps":
        return web.Response(text="<caps/>")
    return web.Response(text=feed(f"Dune {indexer} via {instance}", len(indexer)))


async def main():
    app = web.Application()
    app.add_routes([web.get("/{instance}/api/v2.0/indexers/{indexer}/results/torznab/api", torznab)])
    runner = web.AppRunner(app); await runner.setup(); await web.TCPSite(runner, "127.0.0.1", PORT).start()

    async def search():
        SEEN.clear()
        service = JackettService()
        try:
            results, errors = await service.search("Dune")
        finally:
            await service.close()
        return service, sorted(r["title"] for r in results), errors

    try:
        print("== one Jackett ==")
        service, titles, errors = await search()
        print("  searched:", sorted((i, x, k) for i, x, k, _ in SEEN))
        work = checks.checks()
        print("  startup checks:", sorted(work.keys() - {"qBittorrent"}))
        for task in work.values():
            task.close()

        print("== a second Jackett for rutracker ==")
        os.environ.update(JACKETT_2_URL=f"http://127.0.0.1:{PORT}/two/", JACKETT_2_API_KEY="key-two", JACKETT_2_INDEXERS="rutracker")
        service, titles, errors = await search()
        print("  searched:", sorted((i, x, k) for i, x, k, _ in SEEN))
        print("  results:", titles, "| errors:", errors)
        print("  endpoint of rutracker:", service.endpoint("rutracker"), "| of 1337x:", service.endpoint("1337x"))

        print("== an indexer only on the second list ==")
        os.environ["JACKETT_2_INDEXERS"] = "rutracker, kinozal"
        service, titles, errors = await search()
        print("  indexers:", service.indexers)
        print("  on the second:", sorted(x for i, x, _k, _t in SEEN if i == "two"))

        print("== the second Jackett fails ==")
        DOWN["two"] = True
        service, titles, errors = await search()
        print("  results:", titles)
        print("  errors:", sorted(errors))

        print("== startup checks ==")
        work = checks.checks()
        names = sorted(work.keys() - {"qBittorrent"})
        for name in names:
            try:
                await work[name]
                print(f"  {name}: answered")
            except Exception as ex:
                print(f"  {name}: {ex}")
        for name, task in work.items():
            if name == "qBittorrent":
                task.close()
        DOWN["two"] = False

        print("== a second URL without a key is ignored ==")
        os.environ.pop("JACKETT_2_API_KEY")
        service, titles, errors = await search()
        print("  all on the first:", all(i == "one" for i, *_ in SEEN), "| indexers:", service.indexers)
    finally:
        await runner.cleanup()


asyncio.run(main())
