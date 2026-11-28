"""Startup check of the GameVault server and its API key."""

from modules.gamevault.gamevault_service import GameVaultError, GameVaultService


async def _check_gamevault(service: GameVaultService) -> None:
    status = await service.status()

    if status.get("status") != "HEALTHY":
        raise RuntimeError(f"the server reports {status.get('status')}")

    # Reading one page proves the address and the API key together.
    await service.count()


async def _run() -> None:
    service = GameVaultService()

    try:
        await _check_gamevault(service)
    except GameVaultError as ex:
        raise RuntimeError(str(ex)) from ex


def checks() -> dict:
    # Nothing to check until the module is set up (the checks in tests/
    # count every module as enabled).
    return {"GameVault": _run()} if GameVaultService().configured else {}
