"""/bot update: off until REMOTE_UPDATE is set, only allowed users, only valid branch names, a confirmation only the same person can press, the request file written on confirm and nothing written on cancel, the activity log, and an unwritable data folder."""
import asyncio
import logging
import os
import sys
import tempfile
import types
from pathlib import Path

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("aegis").setLevel(logging.CRITICAL)
m = types.ModuleType("utils.logger"); m.logger = logging.getLogger("aegis"); sys.modules["utils.logger"] = m
c = types.ModuleType("config.settings"); c.settings = types.SimpleNamespace(ALERT_CHANNEL_ID=10); sys.modules["config.settings"] = c
for key in [k for k in os.environ if k.startswith(("PORTAINER_", "REMOTE_UPDATE"))]:
    del os.environ[key]
os.environ["PORTAINER_ALLOWED_USER_IDS"] = "42"

from core import activity_log
import modules.containers.commands.bot as BC
from modules.containers import update_service as US
import isolate  # state files go to a temporary folder

FOLDER = Path(tempfile.mkdtemp(prefix="update-data-", dir=str(isolate.DATA)))
US.REQUEST_FILE = FOLDER / "update_request"
US.BRANCHES_FILE = FOLDER / "update_branches"
US.GIT_DIR = FOLDER / "git"


class Interaction:
    def __init__(self, uid=42):
        self.user = types.SimpleNamespace(id=uid, display_name="t", display_avatar=types.SimpleNamespace(url="https://cdn.example/a.png"))
        self.log = []
        self.response = types.SimpleNamespace(send_message=self._send, edit_message=self._edit)
    async def _send(self, content=None, **k): self.log.append(("send", content, k))
    async def _edit(self, **k): self.log.append(("edit", k.get("content"), k))
    async def edit_original_response(self, **k): self.log.append(("original", None, k))
    async def delete_original_response(self):
        if getattr(self, "delete_fails", False):
            raise RuntimeError("Unknown Message")
        self.log.append(("deleted", None, {}))


def request_text(): return US.REQUEST_FILE.read_text() if US.REQUEST_FILE.exists() else None


async def main():
    cog = BC.BotCog(types.SimpleNamespace())

    print("== the command ==")
    print("  administrators only by default:", BC.BotCog.control_group.default_permissions.administrator)
    print("  subcommands:", sorted(c.name for c in BC.BotCog.control_group.commands))
    parameter = BC.BotCog.update.parameters[0]
    print("  branch option:", parameter.name, "| required:", parameter.required, "| has suggestions:", parameter.autocomplete)

    print("\n== off by default ==")
    i = Interaction(); await cog.update.callback(cog, i, "main")
    print("  REMOTE_UPDATE unset ->", i.log[0][1][:40], "| buttons:", "view" in i.log[0][2], "| file:", request_text())
    os.environ["REMOTE_UPDATE"] = "no"
    print("  REMOTE_UPDATE=no ->", US.enabled())

    os.environ["REMOTE_UPDATE"] = "true"
    print("\n== who and what ==")
    i = Interaction(uid=7); await cog.update.callback(cog, i, "main")
    print("  not in PORTAINER_ALLOWED_USER_IDS ->", i.log[0][1], "| buttons:", "view" in i.log[0][2])
    for name in ("--upload-pack=x", "../x", "a b", "$(id)", "x" * 200, ""):
        i = Interaction(); await cog.update.callback(cog, i, name)
        print(f"  {name[:24]!r:28} -> refused as not a valid branch name:", "is not a valid branch name" in i.log[0][1] and "view" not in i.log[0][2])
    print("  valid_branch:", [US.valid_branch(n) for n in ("main", "feature/ops-additions", "v1.2.0", "a..b", "-x", "a/", "x.lock")])

    print("\n== the branch suggestions ==")
    async def suggest(text="", uid=42):
        return [c.value for c in await cog.update_branches(Interaction(uid=uid), text)]
    print("  no file yet ->", await suggest())
    US.BRANCHES_FILE.write_text("main\nfeature/ops-additions\nfix/Temperature-alert\n\nmain\n--upload-pack=x\na b\n../x\nv1.2.0\n")
    print("  the valid names, once each ->", await suggest())
    print("  typed 'TEMP' (any case) ->", await suggest("TEMP"))
    print("  typed 'zzz' ->", await suggest("zzz"))
    print("  names and values match:", all(c.name == c.value for c in await cog.update_branches(Interaction(), "")))
    print("  a user who may not update ->", await suggest(uid=7))
    US.BRANCHES_FILE.write_text("".join(f"b{n}\n" for n in range(60)))
    print("  at most 25 suggested:", len(await suggest()), "| allowed names read:", len(US.allowed_branches()))
    os.environ["REMOTE_UPDATE"] = "no"
    print("  REMOTE_UPDATE off ->", await suggest())
    os.environ["REMOTE_UPDATE"] = "true"
    US.BRANCHES_FILE.unlink()

    print("\n== patterns and the branches on origin ==")
    origin = US.GIT_DIR / "refs" / "remotes" / "origin"
    for name in ("feature/a", "feature/b/c", "fix/x", "other", "HEAD"):
        (origin / name).parent.mkdir(parents=True, exist_ok=True)
        (origin / name).write_text("0" * 40 + "\n")
    (US.GIT_DIR / "packed-refs").write_text(
        "# pack-refs with: peeled fully-peeled sorted\n"
        + "".join(f"{'1' * 40} {ref}\n" for ref in (
            "refs/remotes/origin/feature/packed", "refs/remotes/origin/fix/x",
            "refs/heads/feature/local", "refs/remotes/upstream/feature/up", "refs/tags/feature/tag"))
    )
    print("  origin branches:", US.origin_branches())
    US.BRANCHES_FILE.write_text("main\nfeature/*\nfix/*\n*\n?x\na[b]\nfeature/../x\n-y\n")
    print("  patterns kept:", US.allowed_patterns())
    print("  suggested:", await suggest())
    print("  typed 'feature/b':", await suggest("feature/b"))
    US.BRANCHES_FILE.write_text("main\nfeature/*\n")
    print("  only feature/*:", await suggest())
    US.BRANCHES_FILE.write_text("main\n")
    print("  a plain list ignores origin:", await suggest())
    US.BRANCHES_FILE.write_text("main\nfeature/*\n")
    import shutil
    shutil.rmtree(US.GIT_DIR)
    print("  no repository files:", await suggest())
    US.BRANCHES_FILE.unlink()

    print("\n== the branches from GitHub ==")
    def origin_url(url, section="origin"):
        US.GIT_DIR.mkdir(parents=True, exist_ok=True)
        (US.GIT_DIR / "config").write_text(f'[core]\n\trepositoryformatversion = 0\n[remote "{section}"]\n\turl = {url}\n\tfetch = +refs/heads/*:refs/remotes/{section}/*\n')
        return US.github_repo()
    for url in ("https://github.com/someone/Some-Repo", "https://github.com/someone/Some-Repo.git", "https://token123@github.com/someone/Some-Repo.git",
                "git@github.com:someone/Some-Repo.git", "ssh://git@github.com/someone/Some-Repo", "https://gitlab.example/someone/Some-Repo.git", "https://github.com/someone"):
        print(f"  {url.replace('token123', 'TOKEN'):50} -> {origin_url(url)}")
    print("  only another remote ->", origin_url("https://github.com/someone/Some-Repo", section="upstream"))
    origin_url("https://github.com/someone/Some-Repo.git")

    calls = []
    answer = {"names": ["main", "feature/live", "bad name", "-x", "feature/live", "fix/other"], "fail": False}
    async def fake_fetch(owner, repo):
        calls.append((owner, repo))
        await asyncio.sleep(answer.get("delay", 0))
        if answer["fail"]:
            raise RuntimeError("HTTP 403")
        return answer["names"]
    async def fake_activity(owner, repo):
        if answer["fail_activity"]:
            raise RuntimeError("HTTP 403")
        return answer["times"]
    answer.update(times={}, fail_activity=False)
    ORIGINAL_ACTIVITY = US._fetch_activity
    asked_ahead = []
    async def fake_ahead(owner, repo, base, name):
        asked_ahead.append(name)
        if name in answer.get("ahead_fails", ()):
            raise RuntimeError("HTTP 403")
        return 0 if name in answer.get("merged", ()) else 2
    US._fetch_branches = fake_fetch
    US._fetch_activity = fake_activity
    US._fetch_ahead = fake_ahead
    US._live.update(names=[], time=0.0, running=False)
    async def settle():
        for _ in range(5):
            await asyncio.sleep(0)
    US.BRANCHES_FILE.write_text("main\nfeature/*\n")
    print("  the first suggestion waits for GitHub and already has the new branch:", await suggest(), "| lookups:", len(calls))
    await settle()
    print("  asked:", calls, "| kept:", US.origin_branches())
    print("  next suggestion:", await suggest())
    await suggest(); await suggest(); await settle()
    print("  not asked again within the time limit: lookups:", len(calls))
    import time as _time
    US._live["time"] = 0.0
    answer.update(delay=0.5, names=["main", "feature/live", "feature/later"]); US.FRESH_WAIT = 0.05
    started = _time.monotonic(); slow = await suggest(); took = _time.monotonic() - started
    print("  a slow GitHub does not hold the reply:", slow, "| answered within the wait:", took < 0.4, "| lookups:", len(calls))
    await suggest(); print("  a second look while it runs starts no other:", len(calls))
    await asyncio.sleep(0.7)
    print("  and the next suggestion has what it found:", await suggest())
    answer["delay"] = 0; US.FRESH_WAIT = 2.0
    US._live["time"] = 0.0
    answer["fail"] = True
    await suggest(); await settle()
    before = len(calls); await suggest(); await settle()
    print("  a failed lookup keeps the last answer:", US.origin_branches(), "| lookups:", before, "| retried at once:", len(calls) != before)
    answer["fail"] = False

    print("\n== branches already merged ==")
    US._live.update(names=[], times={}, merged=set(), time=0.0, running=False); US._merged_cache.clear(); asked_ahead.clear()
    answer.update(names=["main", "feature/live", "feature/done", "fix/other", "fix/done", "release-1.2"], merged={"feature/done", "fix/done", "release-1.2"}, times={})
    US.BRANCHES_FILE.write_text("main\nrelease-1.2\nfeature/*\nfix/*\n")
    await suggest(); await settle()
    print("  merged branches are not suggested (plain names stay):", await suggest(), "| asked GitHub about:", sorted(asked_ahead))
    asked_ahead.clear(); await suggest(); await suggest(); await settle()
    print("  asked again within the time limit:", asked_ahead)
    for name in list(US._merged_cache): US._merged_cache[name] = (US._merged_cache[name][0] - US.MERGED_TTL - 1, US._merged_cache[name][1])
    US._live["time"] = 0.0; asked_ahead.clear(); answer["merged"] = {"fix/done"}
    await suggest(); await settle()
    print("  later it asks again, and a branch that got new commits comes back:", await suggest(), "| asked:", sorted(asked_ahead))
    US._merged_cache.clear(); US._live.update(merged=set(), time=0.0); asked_ahead.clear(); answer["merged"] = {"feature/done", "fix/done"}
    US.MERGED_PER_REFRESH = 2
    await suggest(); await settle()
    print("  at most two asked per refresh:", len(asked_ahead), "| the rest are shown until asked:", await suggest())
    US._live["time"] = 0.0; await suggest(); await settle(); US._live["time"] = 0.0; await suggest(); await settle()
    print("  the next refreshes ask the rest:", await suggest(), "| all asked:", sorted(set(asked_ahead)))
    US.MERGED_PER_REFRESH = 10
    US._merged_cache.clear(); US._live.update(merged=set(), time=0.0); asked_ahead.clear(); answer["ahead_fails"] = {"feature/done"}
    await suggest(); await settle()
    print("  GitHub refuses (rate limit): nothing is hidden by guesswork:", await suggest(), "| stopped after:", len(asked_ahead), "question(s)")
    answer["ahead_fails"] = set()
    US._merged_cache.clear(); US._live.update(merged=set(), time=0.0); asked_ahead.clear(); answer["names"] = ["feature/live", "feature/done"]
    await suggest(); await settle()
    print("  no main among the branches: nothing is filtered:", await suggest(), "| asked:", asked_ahead)
    answer.update(names=["main", "feature/live", "bad name", "-x", "feature/live", "fix/other"], merged=set())
    US._merged_cache.clear(); US._live.update(merged=set(), names=[], times={}, time=0.0); US.BRANCHES_FILE.write_text("main\nfeature/*\n")

    print("\n== newest branches first ==")
    async def get(owner, repo, path, params):
        return [
            {"ref": "refs/heads/feature/a", "timestamp": "2026-11-20T10:00:00Z", "activity_type": "push"},
            {"ref": "refs/heads/feature/a", "timestamp": "2026-11-28T21:15:47Z", "activity_type": "branch_creation"},
            {"ref": "refs/heads/feature/a", "timestamp": "2026-11-25T08:00:00Z", "activity_type": "force_push"},
            {"ref": "refs/heads/feature/gone", "timestamp": "2026-11-29T08:00:00Z", "activity_type": "branch_deletion"},
            {"ref": "refs/tags/v1", "timestamp": "2026-11-29T09:00:00Z", "activity_type": "push"},
            {"ref": "refs/heads/fix/b", "timestamp": "2026-11-27T12:00:00Z", "activity_type": "push"},
            {"ref": "refs/heads/fix/c", "activity_type": "push"}, "junk", {"timestamp": "2026-11-29T00:00:00Z"},
        ]
    saved_get = US._github_get
    US._github_get = get
    print("  newest activity per branch, deletions and tags ignored:", await ORIGINAL_ACTIVITY("o", "r"))
    US._github_get = saved_get
    answer["names"] = ["main", "feature/old", "feature/live", "feature/none", "fix/other", "docs/x"]
    answer["times"] = {"feature/live": "2026-11-28T21:15:47Z", "feature/old": "2026-11-20T10:00:00Z", "fix/other": "2026-11-30T07:00:00Z", "docs/x": "2026-12-01T00:00:00Z"}
    US.BRANCHES_FILE.write_text("main\nfeature/*\nfix/*\n")
    US._live.update(names=[], times={}, time=0.0, running=False)
    await suggest(); await settle()
    print("  main first, then by date, then the undated by name:", await suggest())
    answer["fail_activity"] = True
    US._live["time"] = 0.0
    await suggest(); await settle()
    print("  without the dates they are listed by name:", await suggest())
    answer["fail_activity"] = False
    answer["times"] = {}

    US._live.update(names=[], times={}, time=0.0, running=False)
    US.GIT_DIR.joinpath("config").unlink()
    print("  no github.com origin: nothing asked:", await suggest(), "| lookups:", len(calls))
    US.BRANCHES_FILE.unlink()

    print("\n== the confirmation ==")
    i = Interaction(); await cog.update.callback(cog, i, " fix/temperature-alert-layout ")
    k = i.log[0][2]
    print("  question:", k["embed"].title.split(" ", 1)[1], "| private:", k["ephemeral"], "| buttons:", [b.label for b in k["view"].children])
    view = k["view"]
    print("  someone else may press:", await view.interaction_check(Interaction(uid=7)))
    print("  the same person may press:", await view.interaction_check(Interaction()))
    press = Interaction(); await view.children[1].callback(press)
    print("  Cancel ->", press.log[0][1], "| file:", request_text())

    print("\n== update now ==")
    i = Interaction(); await cog.update.callback(cog, i, "fix/temperature-alert-layout")
    before = len(activity_log.since(0, "bot_update"))
    press = Interaction(uid=42); await i.log[0][2]["view"].children[0].callback(press)
    text = request_text()
    lines = dict(line.split("=", 1) for line in text.strip().splitlines())
    print("  reply ->", press.log[0][1].split("(")[0].strip(), "| request id in the reply:", lines["id"] in press.log[0][1])
    print("  file keys:", sorted(lines), "| branch:", lines["branch"], "| by:", lines["by"], "| mode:", oct(US.REQUEST_FILE.stat().st_mode & 0o777))
    print("  time is now:", abs(int(lines["time"]) - __import__("time").time()) < 5)
    print("  activity log:", len(activity_log.since(0, "bot_update")) - before)
    i = Interaction(); await cog.update.callback(cog, i, "main")
    await i.log[0][2]["view"].children[0].callback(Interaction())
    again = dict(line.split("=", 1) for line in request_text().strip().splitlines())
    print("  a second request has a new id:", again["id"] != lines["id"], "| branch:", again["branch"])

    print("\n== the reply is removed again ==")
    default_delay = BC.REPLY_SECONDS
    BC.REPLY_SECONDS = 0.05
    i = Interaction(); await cog.update.callback(cog, i, "main")
    press = Interaction(uid=42); await i.log[0][2]["view"].children[0].callback(press)
    print("  right after pressing:", [entry[0] for entry in press.log], "| text kept for now:", "requested" in press.log[0][1])
    await asyncio.sleep(0.3)
    print("  a moment later:", [entry[0] for entry in press.log], "| tasks left:", len(BC._tasks))
    i = Interaction(); await cog.update.callback(cog, i, "main")
    press = Interaction(uid=42); press.delete_fails = True; await i.log[0][2]["view"].children[0].callback(press)
    await asyncio.sleep(0.3)
    print("  the message is already gone -> no error:", [entry[0] for entry in press.log], "| tasks left:", len(BC._tasks))
    i = Interaction(); await cog.update.callback(cog, i, "main")
    press = Interaction(uid=42); await i.log[0][2]["view"].children[1].callback(press)
    await asyncio.sleep(0.3)
    print("  Cancel keeps its text:", [entry[0] for entry in press.log])
    saved = US.REQUEST_FILE; US.REQUEST_FILE = Path("/proc/forbidden/update_request")
    i = Interaction(); await cog.update.callback(cog, i, "main")
    press = Interaction(uid=42); await i.log[0][2]["view"].children[0].callback(press)
    await asyncio.sleep(0.3)
    print("  an error is not removed:", [entry[0] for entry in press.log])
    US.REQUEST_FILE = saved
    BC.REPLY_SECONDS = default_delay
    print("  default delay under the ten seconds the host needs:", default_delay, default_delay < 10)

    print("\n== the data folder cannot be written ==")
    saved = US.REQUEST_FILE
    US.REQUEST_FILE = Path("/proc/forbidden/update_request")
    i = Interaction(); await cog.update.callback(cog, i, "main")
    press = Interaction(); await i.log[0][2]["view"].children[0].callback(press)
    print("  ->", press.log[0][1][:46])
    US.REQUEST_FILE = saved

asyncio.run(main())
