"""GameVault game library: status, search, recent additions, new game alerts and re-indexing."""

from core.modules import Module


MODULE = Module(
    name="gamevault",
    description="GameVault game library: status, search, recent additions, new game alerts and re-indexing.",
    required=(
        "GAMEVAULT_URL",
        "GAMEVAULT_API_KEY",
    ),
    monitors=(
        "modules.gamevault.library_monitor:LibraryMonitor",
    ),
    startup_checks="modules.gamevault.checks:checks",
)
