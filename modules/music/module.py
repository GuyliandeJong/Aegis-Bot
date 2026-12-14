"""Music discovery: new albums picked from your Last.fm listening and downloaded."""

from core.modules import Module


MODULE = Module(
    name="music",
    description="Music discovery: new albums picked from your Last.fm listening and downloaded.",
    required=(
        "LASTFM_API_KEY",
        "LASTFM_USER",
    ),
    monitors=("modules.music.discovery_monitor:DiscoveryMonitor",),
)
