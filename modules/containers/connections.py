"""
Where a container can be reached, read from Docker's inspect data.

published() gives the ports open on the server, internal() the addresses
other containers on the same Docker network can use.
"""

from urllib.parse import urlsplit

from utils import env

ANY_ADDRESS = {"", "0.0.0.0", "::"}
LOOPBACK = {"127.0.0.1", "::1"}
HTTPS_PORTS = {"443", "8443", "9443"}
# These networks do not resolve container names.
UNNAMED_NETWORKS = {"bridge", "host", "none"}
MAX_LINES = 8


def host_address() -> str:
    """CONTAINER_LINK_HOST without a scheme, port or path; empty when unset."""
    value = env.text("CONTAINER_LINK_HOST")

    if not value:
        return ""

    # A bare IPv6 address needs brackets to be read as a host.
    if value.count(":") > 1 and "[" not in value and "://" not in value:
        value = f"[{value}]"

    try:
        return urlsplit(value if "://" in value else f"//{value}").hostname or ""
    except ValueError:
        return ""


def _split(port: str) -> tuple[str, str]:
    number, _, protocol = port.partition("/")
    return number, protocol or "tcp"


def _order(port: str) -> tuple[int, str]:
    number, protocol = _split(port)
    return (int(number) if number.isdigit() else 0), protocol


def bindings(data: dict) -> list[tuple[str, str, str, str]]:
    """
    (address, server port, container port, protocol) for every published
    port. A stopped container has no live ports, so its configured ones
    are used.
    """
    ports = (data.get("NetworkSettings") or {}).get("Ports") or {}

    if not any(ports.values()):
        ports = (data.get("HostConfig") or {}).get("PortBindings") or {}

    found = []

    for port in sorted(ports, key=_order):
        number, protocol = _split(port)

        for binding in ports[port] or []:
            server_port = str(binding.get("HostPort") or "")

            if server_port in ("", "0"):
                continue

            address = str(binding.get("HostIp") or "")
            # Docker lists IPv4 and IPv6 apart; both mean "every address".
            row = ("" if address in ANY_ADDRESS else address, server_port, number, protocol)

            if row not in found:
                found.append(row)

    return found


def _entries(data: dict) -> list[tuple[str, str, str, str, str]]:
    """The bindings, each with its link ("" when it gets none)."""
    rows = bindings(data)
    both = {(row[1], row[2]) for row in rows if row[3] == "udp"}
    entries = []

    for address, server_port, number, protocol in rows:
        host = "" if address in LOOPBACK else address or host_address()
        # A port open for TCP and UDP alike is a peer or DNS port, not a
        # web page. HTTP/3 is the exception.
        web = protocol == "tcp" and (number == "443" or (server_port, number) not in both)
        url = ""

        if host and web:
            scheme = "https" if number in HTTPS_PORTS else "http"
            shown = f"[{host}]" if ":" in host else host
            url = f"{scheme}://{shown}:{server_port}"

        entries.append((address, server_port, number, protocol, url))

    return entries


def links(data: dict) -> list[tuple[str, str]]:
    """
    (server port, URL) for the Open buttons. Discord refuses a whole
    message over a button address it finds invalid, so a host name
    without a dot is left out here; the panel still shows its link.
    """
    return [
        (entry[1], entry[4])
        for entry in _entries(data)
        if entry[4] and "." in (urlsplit(entry[4]).hostname or "")
    ]


def published(data: dict) -> list[str]:
    """One line per port open on the server, with a link for TCP ports."""
    lines = []

    for address, server_port, number, protocol, url in _entries(data):
        target = f"container port {number}/{protocol}"

        if address in LOOPBACK:
            lines.append(f"`{server_port}` → {target} (only on the server itself)")
            continue

        lines.append(f"{url or f'`{server_port}`'} → {target}")

    return lines


def internal(data: dict, name: str) -> list[str]:
    """name:port for every TCP port, when Docker resolves the name."""
    networks = (data.get("NetworkSettings") or {}).get("Networks") or {}

    if not set(networks) - UNNAMED_NETWORKS:
        return []

    ports = set((data.get("Config") or {}).get("ExposedPorts") or {})
    ports |= set((data.get("HostConfig") or {}).get("PortBindings") or {})

    return [
        f"`{name}:{_split(port)[0]}`"
        for port in sorted(ports, key=_order)
        if _split(port)[1] == "tcp"
    ]


def note(data: dict) -> str:
    """Why no port is published, when the network mode is the reason."""
    mode = str((data.get("HostConfig") or {}).get("NetworkMode") or "")

    if mode == "host":
        return "Uses the server's own network: its ports are open on the server directly."

    if mode.startswith("container:"):
        return "Shares another container's network: its ports are listed on that container."

    return ""


def shorten(lines: list[str]) -> str:
    """The lines as one field value, cut after MAX_LINES."""
    shown = lines[:MAX_LINES]

    if len(lines) > MAX_LINES:
        shown.append(f"and {len(lines) - MAX_LINES} more")

    return "\n".join(shown)
