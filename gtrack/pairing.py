"""Network address lookup and the pairing link the phone reads from the QR code.

Pairing link format (v1), read by the Android app's scanner:
    gtrack://pair?v=1&host=192.168.1.20&port=8765&token=<hex>&name=<PC name>
Personal codes from the web page add &user=<DB login>&userName=<friendly name>;
shared-device codes add &location=<p2_lagerort>&locationName=<name> instead.
"""

from __future__ import annotations

import socket
from urllib.parse import urlencode

PAIRING_SCHEME = "gtrack://pair"


def computer_name() -> str:
    return socket.gethostname()


def local_ipv4_addresses() -> list[str]:
    """LAN addresses of this PC, the one with the default route first."""
    addresses: list[str] = []
    primary = _default_route_address()
    if primary:
        addresses.append(primary)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = str(info[4][0])
            if address not in addresses and _is_lan(address):
                addresses.append(address)
    except OSError:
        pass
    return addresses


def pairing_uri(host: str, port: int, token: str, name: str, user: str = "", user_name: str = "",
                location: str = "", location_name: str = "") -> str:
    params: dict[str, object] = {"v": 1, "host": host, "port": port, "token": token, "name": name}
    if user:
        # Personal pairing: the phone shows whose orders it lists. Older app builds ignore these.
        params.update(user=user, userName=user_name or user)
    if location:
        # Shared device: the phone lists all orders of this stock location.
        params.update(location=location, locationName=location_name or location)
    return f"{PAIRING_SCHEME}?{urlencode(params)}"


def _default_route_address() -> str | None:
    # Connecting a UDP socket sends nothing; it only makes Windows pick the outgoing interface.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            address = s.getsockname()[0]
        except OSError:
            return None
    return address if _is_lan(address) else None


def _is_lan(address: str) -> bool:
    return not (address.startswith("127.") or address.startswith("169.254.") or address == "0.0.0.0")
