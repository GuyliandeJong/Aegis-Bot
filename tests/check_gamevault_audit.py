"""The library audit: only the library folders are read, archives without a type tag or a version are named, the same game at the same version twice (also across folders) and lower versions next to a higher one are found, leftover .partial files and empty folders are listed, hidden entries, symlinks and other files are ignored, nothing is changed, and /gamevault audit is for administrators, needs PC_GAMES_DIR and attaches a long list."""
import asyncio
import logging
import os
import sys
import tempfile
import types
from pathlib import Path

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("GAMEVAULT_", "JACKETT_", "PC_GAMES"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
os.environ.update(GAMEVAULT_URL="http://gamevault.example.test", GAMEVAULT_API_KEY="k")

import discord
from modules.gamevault import audit
import modules.gamevault.commands.gamevault as GCmd
import isolate  # state files go to a temporary folder

GAMES = Path(tempfile.mkdtemp(prefix="gv-audit-", dir=str(isolate.DATA)))


def make(relative, size=10):
    path = GAMES / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def rel(paths):
    return sorted(os.path.relpath(p, GAMES) for p in paths)


class Interaction:
    def __init__(self, admin=True):
        self.user = types.SimpleNamespace(id=1, display_name="t", guild_permissions=types.SimpleNamespace(administrator=admin))
        self.log, self.files = [], []
        self.response = types.SimpleNamespace(defer=self._defer, send_message=self._send, is_done=lambda: any(e[0] in ("defer", "send") for e in self.log))
        self.followup = types.SimpleNamespace(send=self._follow)
    async def _defer(self, **k): self.log.append(("defer",))
    async def _send(self, content=None, **k): self.log.append(("send", content))
    async def _follow(self, content=None, **k):
        self.files.append(k.get("file")); self.log.append(("follow", content))


async def main():
    make("Windows/Stoneshard/Stoneshard (v0.9.4.25) (W_P) (2020).7z")
    make("Windows/Prodeus/Prodeus (v2026.10.10) (W_S).7z")
    make("Windows/Hades II/Hades II (v1.2.0) (W_P).7z")
    make("_updates/Hades II/Hades II (v1.3.0) (W_P).7z")
    make("Windows/Cairn/Cairn (v1.1.638) (W_P) (2026).zip")
    make("_updates/Cairn/Cairn (v1.1.638) (W_P) (2026).zip")
    make("Windows/No Tag/No Tag (v1.0.5).7z")
    make("Windows/No Version/No Version (W_P).7z")
    make("Windows/Placeholder/Placeholder (v1.0.0) (W_P).7z")
    make("Windows/Build Label/Build Label (v21737428) (W_P).7z")
    make("Windows/Odd Label/Odd Label (v20240321-110145-gentle-wolf) (W_S).7z")
    make("Windows/Two Labels/Two Labels (v21737428) (W_P).7z")
    make("_updates/Two Labels/Two Labels (v21737500) (W_P).7z")
    make("Windows/Busy/Busy (v1.0.1) (W_P).7z.partial")
    make("Linux/Tux/Tux (v2.0.1) (L_P).tar")
    make("Windows/Notes/readme.txt")
    make("Windows/.hidden/Hidden (v1.0.1) (W_P).7z")
    make("Other Game/Other (v1.0.1) (W_P).7z")
    (GAMES / "Windows" / "Empty Folder").mkdir()
    (GAMES / "Windows" / "Link").symlink_to(GAMES / "Other Game")

    print("== the scan ==")
    scanned = audit.scan(str(GAMES))
    print("  archives:", len(scanned["files"]), "| folders:", sorted({f["folder"] for f in scanned["files"]}))
    print("  hidden, symlinked and outside files left out:", not any(s in f["path"] for f in scanned["files"] for s in (".hidden", "Link", "Other Game")))
    print("  a folder that does not exist:", audit.scan(str(GAMES / "nope")))
    print("  type tags:", audit.kind("A (v1) (W_P).7z"), audit.kind("A (v1) (L_SW).7z"), audit.kind("A (v1).7z"))
    print("  the same game, a different version:", audit.title_key("Hades II (v1.2.0) (W_P).7z") == audit.title_key("Hades II (v1.3.0) (W_P).7z"))
    print("  labels:", audit.label("A (v21737428) (W_P).7z"), "|", audit.label("A (v1.0.0) (W_P).7z"), "|", audit.label("A (v1.0) (W_P).7z"), "|", audit.label("A (W_P).7z"))
    print("  the same title, another type tag:", audit.title_key("Hades II (v1.2.0) (W_P).7z") == audit.title_key("Hades II (v1.2.0) (W_S).7z"))

    print("== the audit ==")
    before = sorted(p.relative_to(GAMES).as_posix() for p in GAMES.rglob("*"))
    result = audit.audit(scanned)
    print("  untagged:", rel(result["untagged"]))
    print("  unversioned:", rel(result["unversioned"]))
    print("  duplicates:", [rel(g) for g in result["duplicates"]])
    print("  older:", rel(result["older"]))
    print("  partial:", rel(result["partial"]))
    print("  empty:", rel(result["empty"]))
    print("  nothing changed on disk:", before == sorted(p.relative_to(GAMES).as_posix() for p in GAMES.rglob("*")))

    print("== the report ==")
    text = GCmd.audit_report(result, str(GAMES), len(scanned["files"]))
    print("  " + text.splitlines()[0])
    print("  groups:", [l.split(":")[0] for l in text.splitlines() if l and not l.startswith(("-", "Library"))])
    clean = GCmd.audit_report(audit.audit({"files": [], "partial": [], "empty": []}), str(GAMES), 0)
    print("  nothing found:", clean.splitlines()[-1])

    print("== the command ==")
    cog = GCmd.GameVaultCog(types.SimpleNamespace())
    print("  registered:", "audit" in {c.name for c in GCmd.GameVaultCog.gamevault.commands})
    i = Interaction(); await cog.audit.callback(cog, i); print("  without PC_GAMES_DIR ->", i.log[0][1])
    os.environ["PC_GAMES_DIR"] = str(GAMES)
    i = Interaction(admin=False); await cog.audit.callback(cog, i); print("  by a member ->", i.log[0][1])
    i = Interaction(); await cog.audit.callback(cog, i); print("  by an admin ->", i.log[1][1].splitlines()[0], "| attached:", i.files[-1])
    for n in range(80): make(f"Windows/Many {n:02d}/Many {n:02d}.7z")
    i = Interaction(); await cog.audit.callback(cog, i)
    print("  a long list ->", i.log[1][1].splitlines()[0], "| attached:", i.files[-1].filename, "| lines in it:", i.files[-1].fp.read().decode().count("\n") > 80)
    os.environ.pop("PC_GAMES_DIR", None)


asyncio.run(main())
