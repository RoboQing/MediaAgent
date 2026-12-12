"""Exact HTTP authorities and the WebUI's DNS-rebinding-safe LAN defaults."""

import ipaddress
import re
from typing import NamedTuple


LAN_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
    "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10",
))
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)


class Authority(NamedTuple):
    host: str | ipaddress.IPv4Address | ipaddress.IPv6Address
    port: int | None


def parse_authority(value):
    """Return the normalized host and optional port, rejecting ambiguous literals and URLs."""
    match = re.fullmatch(r"(?:\[([a-fA-F0-9:.]+)\]|([a-zA-Z0-9.-]+))(?::([0-9]{1,5}))?", value)
    if not match or match[3] and not 1 <= int(match[3]) <= 65535:
        return None
    port = int(match[3]) if match[3] else None
    if match[1]:
        try:
            return Authority(ipaddress.IPv6Address(match[1]), port)
        except ValueError:
            return None
    name = match[2].lower()
    try:
        return Authority(ipaddress.IPv4Address(name), port)
    except ValueError:
        pass
    labels = name.removesuffix(".").split(".")
    if len(name.removesuffix(".")) > 253 or not all(LABEL.fullmatch(label) for label in labels):
        return None
    # Browsers can interpret numeric DNS labels as abbreviated, octal or hex IPv4.
    if all(re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", label) for label in labels):
        return None
    return Authority(name, port)


def lan_host(host):
    if isinstance(host, str):
        return "." not in host or host.removesuffix(".").endswith(".local")
    return host is not None and any(host in network for network in LAN_NETWORKS)
