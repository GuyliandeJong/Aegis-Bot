"""Music discovery: new albums picked from your ListenBrainz listening and downloaded."""

from core.modules import Module


MODULE = Module(
    name="music",
    description="Music discovery: new albums picked from your ListenBrainz listening and downloaded.",
    required=(
        "LISTENBRAINZ_USER",
        "LISTENBRAINZ_TOKEN",
    ),
    monitors=("modules.music.discovery_monitor:DiscoveryMonitor",),
)
