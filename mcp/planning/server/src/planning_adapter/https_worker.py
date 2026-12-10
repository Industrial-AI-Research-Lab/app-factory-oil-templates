"""Isolated HTTPS download: planning's only HTTPS path. The supervising process bounds the total time, DNS and TLS included.

Every hop is checked before it is followed: https, a host on the allowlist, and public addresses only. The socket
connects to the address validated here, so the name is not resolved a second time. Works-csv applies the same
`public_address` and URL rules in its pipeline worker; keep the two copies identical.
"""

import http.client
import ipaddress
import json
import socket
import ssl
import sys
import time
from urllib.parse import urljoin, urlsplit

SUCCESS, FAILED, TOO_LARGE, TIMED_OUT, FORBIDDEN, INVALID = (bytes([n]) for n in (0, 1, 2, 3, 5, 6))
_REDIRECTS = (301, 302, 303, 307, 308)


class Refused(Exception):
    def __init__(self, status):
        self.status = status


def public_address(raw: str) -> bool:
    """True only for a global unicast address; text that is not an IP address is not public.

    IPv4-mapped, 6to4 and NAT64 addresses are judged by the IPv4 address they carry. The deprecated site-local
    range fec0::/10 is refused by name: some Python versions report it as global.
    """
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in ipaddress.ip_network("fec0::/10"):
            return False
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip.sixtofour is not None:
            ip = ip.sixtofour
        elif ip in ipaddress.ip_network("64:ff9b::/96"):
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return not (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


class Connection(http.client.HTTPSConnection):
    """HTTPS to a pre-validated address; SNI and the certificate check use the host name."""

    def __init__(self, hostname, address, port, timeout):
        super().__init__(hostname, port, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def validate_url(url, allowed):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise Refused(INVALID) from None
    if (parts.scheme != "https" or not parts.hostname or not parts.path.strip("/")
            or parts.username or parts.password or parts.fragment or port == 0):
        raise Refused(INVALID)
    if parts.hostname.lower() not in allowed:
        raise Refused(FORBIDDEN)
    return parts


def target(url, allowed):
    """Validate the URL, resolve the host now and refuse if any answer is not public; return (parts, address to pin)."""
    parts = validate_url(url, allowed)
    hostname, port = parts.hostname.lower(), parts.port
    addresses = [str(info[4][0]) for info in socket.getaddrinfo(hostname, port or 443, type=socket.SOCK_STREAM)]
    if not addresses:
        raise Refused(FAILED)
    for address in addresses:
        if not public_address(address):
            raise Refused(FORBIDDEN)
    return parts, addresses[0]


def download(request):
    current, deadline, limit = request["url"], request["deadline"], request["limit"]
    allowed = frozenset(request["allowed"])
    for attempt in range(request["redirects"] + 1):
        remaining(deadline)
        parts, address = target(current, allowed)
        hostname = parts.hostname.lower()
        authority = f"[{hostname}]" if ":" in hostname else hostname
        if parts.port not in (None, 443):
            authority += f":{parts.port}"
        connection = Connection(hostname, address, parts.port or 443, remaining(deadline))
        response = None
        try:
            path = parts.path + (("?" + parts.query) if parts.query else "")
            connection.request("GET", path, headers={"Host": authority, "Accept-Encoding": "identity"})
            response = connection.getresponse()
            if response.status in _REDIRECTS:
                location = response.getheader("Location")
                if not location or attempt >= request["redirects"]:
                    raise Refused(FAILED)
                # The next hop is validated again at the top of the loop.
                current = urljoin(current, location)
                continue
            if response.status != 200:
                raise Refused(FAILED)
            declared = response.getheader("Content-Length")
            if declared is not None:
                size = int(declared)
                if size < 0:
                    raise Refused(FAILED)
                if size > limit:
                    raise Refused(TOO_LARGE)
            out = bytearray()
            while True:
                remaining(deadline)
                chunk = response.read1(65536)
                remaining(deadline)
                if not chunk:
                    return bytes(out)
                if len(out) + len(chunk) > limit:
                    raise Refused(TOO_LARGE)
                out.extend(chunk)
        finally:
            if response is not None:
                response.close()
            connection.close()
    raise Refused(FAILED)


def main():
    try:
        payload = download(json.loads(sys.stdin.buffer.read()))
        status = SUCCESS
    except Refused as exc:
        status, payload = exc.status, b""
    except TimeoutError:
        status, payload = TIMED_OUT, b""
    except Exception:
        status, payload = FAILED, b""
    sys.stdout.buffer.write(status + payload)


if __name__ == "__main__":
    main()
