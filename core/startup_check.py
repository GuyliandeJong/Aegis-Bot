"""
Checks at startup that every service the bot depends on answers.

Without this, a wrong password or a stopped container only shows up
when someone runs a command that needs it. The result is logged, and
anything unreachable is reported once in the alert channel.

The checks come from the enabled modules: a module's startup_checks
function returns {name: coroutine} (see core/modules.py).

A service that did not answer is checked again every minute, for
STARTUP_RECHECK_MINUTES (default 30). One message says when services
answer again, and one says which are still down when that time is over.
"""

import asyncio
import time

import aiohttp

from core import modules, open_alerts
from utils.logger import logger
from utils import env


# Each service gets this long to answer.
CHECK_TIMEOUT = 15

# How often a service that did not answer is asked again.
RECHECK_INTERVAL = 60

_tasks: set = set()


def recheck_seconds() -> int:
    """How long failed services are asked again; 0 turns it off."""
    minutes = env.number("STARTUP_RECHECK_MINUTES", 30, low=0)

    return minutes * 60


def _describe(ex: BaseException) -> str:
    if isinstance(ex, asyncio.TimeoutError):
        return f"no answer within {CHECK_TIMEOUT} seconds"

    if isinstance(ex, aiohttp.ClientResponseError):
        if ex.status == 401:
            return "the login was refused"

        return f"HTTP {ex.status}"

    if isinstance(ex, aiohttp.ClientConnectorError):
        return "could not connect"

    # qBittorrent's errors end with the address that was asked; the
    # alert channel only needs the status.
    text = str(ex).split(", message=")[0].strip()

    return text[:200] if text else type(ex).__name__


def module_checks() -> dict:
    """{name: coroutine} from every enabled module that has checks."""
    checks = {}

    for module in modules.discover():
        if not module.startup_checks or not modules.enabled(module.name):
            continue

        try:
            checks.update(modules.resolve(module.startup_checks)())
        except Exception:
            logger.exception("[StartupCheck] Checks of %s failed to start.", module.name)

    return checks


async def _answers(checks: dict, names) -> dict:
    """{name: None when it answered, else the reason} for the named checks."""
    wanted = [name for name in names if name in checks]

    # The checks of the other services are built too, and never awaited.
    for name, check in checks.items():
        if name not in wanted:
            check.close()

    names = wanted

    results = await asyncio.gather(
        *(asyncio.wait_for(checks[name], timeout=CHECK_TIMEOUT) for name in names),
        return_exceptions=True,
    )

    return {
        name: _describe(result) if isinstance(result, BaseException) else None
        for name, result in zip(names, results)
    }


def _minutes(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))

    return f"{minutes} minute" + ("" if minutes == 1 else "s")


async def watch(notification_service, failures: list[tuple[str, str]], started: float | None = None) -> None:
    """
    Ask the services in `failures` again until they answer or the time is up.

    Posts "Services reachable again" each time some of them answer, and
    once "Services still not reachable" when the time is over.
    """
    limit = recheck_seconds()
    started = time.monotonic() if started is None else started
    pending = dict(failures)

    while pending and time.monotonic() - started + RECHECK_INTERVAL <= limit:
        await asyncio.sleep(RECHECK_INTERVAL)

        try:
            answers = await _answers(module_checks(), list(pending))
        except Exception:
            logger.exception("[StartupCheck] The check again failed.")
            continue

        back = [name for name, reason in answers.items() if reason is None]

        for name, reason in answers.items():
            if reason is not None:
                pending[name] = reason

        if not back:
            continue

        for name in back:
            del pending[name]
            logger.info("[StartupCheck] %s answers again.", name)

        description = "\n".join(
            f"• **{name}** answers again, {_minutes(time.monotonic() - started)} after the bot started"
            for name in back
        )

        if pending:
            description += "\n\nStill not reachable:\n" + "\n".join(
                f"• **{name}**: {reason}" for name, reason in pending.items()
            )

        await notification_service.success(
            title="Services reachable again",
            # Changes the first message once all of them answer.
            resolves=() if pending else "startup",
            description=description,
        )

    if pending:
        await notification_service.warning(
            title="Services still not reachable",
            problem="startup",
            description=(
                f"Still no answer {_minutes(limit)} after the bot started "
                "(the check is not repeated):\n"
                + "\n".join(f"• **{name}**: {reason}" for name, reason in pending.items())
            ),
        )


def _start_watch(notification_service, failures) -> None:
    if recheck_seconds() <= 0:
        return

    task = asyncio.create_task(watch(notification_service, failures))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def run(notification_service, checks: dict | None = None) -> list[tuple[str, str]]:
    """
    Check every service and return the failures as (name, reason).

    Failures are posted to the alert channel as one message.
    """
    again = checks is None

    if checks is None:
        checks = module_checks()

    results = await asyncio.gather(
        *(
            asyncio.wait_for(check, timeout=CHECK_TIMEOUT)
            for check in checks.values()
        ),
        return_exceptions=True,
    )

    failures = []

    for name, result in zip(checks, results):
        if isinstance(result, BaseException):
            reason = _describe(result)
            failures.append((name, reason))
            logger.warning(
                "[StartupCheck] %s is not reachable: %s",
                name,
                reason,
            )
        else:
            logger.info("[StartupCheck] %s answered.", name)

    if failures:
        # Each start is a problem of its own, not the one from last time.
        open_alerts.close("startup")

        await notification_service.warning(
            title="Services not reachable at startup",
            problem="startup",
            description=(
                "Commands that need these will fail until they are "
                "reachable again:\n"
                + "\n".join(
                    f"• **{name}**: {reason}"
                    for name, reason in failures
                )
            ),
        )

        # Checks that were handed in cannot be built again.
        if again:
            _start_watch(notification_service, failures)

    return failures
