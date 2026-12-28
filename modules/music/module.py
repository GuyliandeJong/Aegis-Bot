"""Music discovery and daily mixes from your ListenBrainz listening."""

from core.modules import Module


MODULE = Module(
    name="music",
    description="Music discovery (new albums downloaded) and daily Jellyfin mixes, from your ListenBrainz listening.",
    required=(
        "LISTENBRAINZ_USER",
        "LISTENBRAINZ_TOKEN",
    ),
    monitors=(
        "modules.music.discovery_monitor:DiscoveryMonitor",
        "modules.music.playlist_monitor:PlaylistMonitor",
        "modules.music.rotation_monitor:RotationMonitor",
    ),
)
