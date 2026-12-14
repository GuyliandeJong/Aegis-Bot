"""Finding a game's real version inside its archive: the version read as written from the folder at the top or a setup file (1.07.1, not 1.7.1), builds, placeholders ignored, the file name suggested with the version in front of the type tag, zip and tar read by name only, archives that cannot be read listed apart, nothing changed on disk, and /gamevault versions for administrators with a cap and a long list attached."""
import asyncio
import logging
import os
import sys
import tarfile
import tempfile
import types
import zipfile
from pathlib import Path

logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s %(name)s: %(message)s")
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10, DISCORD_USER_ID="42"); sys.modules["config.settings"] = c
for name in [k for k in os.environ if k.startswith(("GAMEVAULT_", "JACKETT_", "PC_GAMES"))]:
    del os.environ[name]  # the container's real .env must not change the defaults
os.environ.update(GAMEVAULT_URL="http://gamevault.example.test", GAMEVAULT_API_KEY="k")

import discord
from modules.gamevault import archive_versions as AV, audit, repackage
import modules.gamevault.commands.gamevault as GCmd
import isolate  # state files go to a temporary folder

GAMES = Path(tempfile.mkdtemp(prefix="gv-versions-", dir=str(isolate.DATA)))


def make_zip(relative, members):
    path = GAMES / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for member in members:
            archive.writestr(member, "x")
    return path


def make_tar(relative, members):
    path = GAMES / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    source = GAMES / "_src"
    source.mkdir(exist_ok=True)
    (source / "f").write_bytes(b"x")
    with tarfile.open(path, "w") as archive:
        for member in members:
            archive.add(source / "f", arcname=member)
    return path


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
    print("== reading a version from names ==")
    for names in (
        ["Armored.Core.VI.v1.07.1-GROUP/a.bin"],
        ["Prodeus [FitGirl Repack]/setup.exe", "Prodeus [FitGirl Repack]/fg-01.bin"],
        ["Game/setup_game_1.2.3_(64bit)_(81108).exe"],
        ["Hades II Build 20598772-RUNE/x"],
        ["Placeholder.v1.0.0-GROUP/x"],
        ["Two.v2.1.0-A/x", "Two.v2.3.4.exe"],
        ["EPN mods 26.08.25.7z", "Echo Point Nova/x"],
        ["Game.v2.3.4.exe", "Game.v2.3.4.7z"],
        ["Game/setup_Game_2.3.4.exe", "Game.v9.9.9.exe"],
        ["a/deep/er/setup_x_9.9.9.exe"],
        [],
    ):
        print("  ", [(h["label"], h["where"]) for h in AV.hints(names)])

    print("== the name it would get ==")
    print("  ", AV.suggest("Armored Core VI (v1.0.0) (W_P) (2023).7z", "v1.07.1"))
    print("  ", AV.suggest("No Version (W_P).7z", "v2.0"))
    print("  ", AV.suggest("Bare.7z", "v2.0"))
    print("  ", AV.suggest("Hades II (v1.0) (W_P).zip", "v20598772"))

    print("== reading the names of an archive ==")
    z = make_zip("Windows/Z/Z (v1.0.0) (W_P).zip", ["Zed.v3.4.5-G/a.bin", "Zed.v3.4.5-G/b/c.dll"])
    t = make_tar("Windows/T/T (v1.0.0) (W_P).tar", ["Tee.v6.7.8-G/a.bin"])
    print("  zip:", AV.member_names(str(z)), "| tar:", AV.member_names(str(t)))
    broken = GAMES / "Windows" / "B" / "B (W_P).zip"; broken.parent.mkdir(parents=True); broken.write_bytes(b"not a zip")
    print("  a broken zip:", AV.member_names(str(broken)), "| a missing file:", AV.member_names(str(GAMES / "nope.zip")), "| a text file:", AV.member_names(str(GAMES / "x.txt")))
    saved = repackage.find_7z; repackage.find_7z = lambda: None
    print("  a .7z without 7-Zip:", AV.member_names(str(GAMES / "Windows" / "a.7z")))
    repackage.find_7z = saved
    print("  the limit:", len(AV.member_names(str(make_zip("Windows/L/L (W_P).zip", [f"d/{n}" for n in range(30)])), 10)))

    print("== the command ==")
    make_zip("Windows/Armored Core VI/Armored Core VI (v1.0.0) (W_P) (2023).zip", ["Armored.Core.VI.v1.07.1-GROUP/a.bin"])
    make_zip("Windows/Plain/Plain (v1.0) (W_P).zip", ["Plain Game [FitGirl Repack]/setup.exe"])
    make_zip("Windows/Known/Known (v2.0.1) (W_P).zip", ["Known.v2.0.1-G/x"])
    before = sorted(p.relative_to(GAMES).as_posix() for p in GAMES.rglob("*"))
    cog = GCmd.GameVaultCog(types.SimpleNamespace())
    print("  registered:", "versions" in {c.name for c in GCmd.GameVaultCog.gamevault.commands})
    i = Interaction(); await cog.versions.callback(cog, i); print("  without PC_GAMES_DIR ->", i.log[0][1])
    os.environ["PC_GAMES_DIR"] = str(GAMES)
    i = Interaction(admin=False); await cog.versions.callback(cog, i); print("  by a member ->", i.log[0][1])
    i = Interaction(); await cog.versions.callback(cog, i); text = i.log[1][1]
    print("  head:", text.splitlines()[0])
    print("  found:", "found v1.07.1" in text, "| rename:", "rename to: Armored Core VI (v1.07.1) (W_P) (2023).zip" in text, "| a known version left out:", "Known" not in text)
    print("  nothing inside:", [l for l in text.splitlines() if l.startswith("No version in the names")], "| unreadable:", [l for l in text.splitlines() if l.startswith("Could not be read")])
    print("  nothing changed on disk:", before == sorted(p.relative_to(GAMES).as_posix() for p in GAMES.rglob("*")))
    for n in range(80): make_zip(f"Windows/Many {n:02d}/Many {n:02d} (W_P).zip", [f"Many.Game.{n}.v4.{n}.1-G/x"])
    i = Interaction(); await cog.versions.callback(cog, i)
    print("  a long list ->", i.log[1][1].splitlines()[0][:120], "| attached:", i.files[-1].filename)
    clean = GCmd.versions_report([], str(GAMES), 0)
    print("  nothing missing:", clean.splitlines()[-1])
    os.environ.pop("PC_GAMES_DIR", None)


asyncio.run(main())
