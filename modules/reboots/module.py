"""An alert when the message of an update run (Ansible, a script) says that a host needs a reboot."""

from core.modules import Module


MODULE = Module(
    name="reboots",
    description="An alert when the message of an update run says that a host needs a reboot.",
    required=(
        "REBOOT_WEBHOOK_URL",
    ),
    monitors=(
        "modules.reboots.reboot_monitor:RebootMonitor",
    ),
)
