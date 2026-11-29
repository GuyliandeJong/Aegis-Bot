"""GameVault game library: status, search, recent additions, new game alerts, re-indexing and newer versions of your games."""

from core.modules import Module


MODULE = Module(
    name="gamevault",
    description="GameVault game library: status, search, recent additions, new game alerts, re-indexing and newer versions of your games.",
    required=(
        "GAMEVAULT_URL",
        "GAMEVAULT_API_KEY",
    ),
    monitors=(
        "modules.gamevault.library_monitor:LibraryMonitor",
        "modules.gamevault.update_monitor:UpdateMonitor",
        "modules.gamevault.repackage_monitor:RepackageMonitor",
    ),
    startup_checks="modules.gamevault.checks:checks",
)
