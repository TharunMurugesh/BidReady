"""Server-side request forgery guard: the API only fetches public http(s) addresses.

Every URL (and every redirect target) is resolved and refused when any address is loopback, private, link-local,
multicast, reserved or a cloud metadata address. Tests and trusted intranets can opt out with
WEBAPI_ALLOW_PRIVATE_NETWORKS=1.
"""

import ipaddress
import socket
import time
from urllib.parse import urlparse

from . import config


class BlockedURL(Exception):
    pass


def _bad_ip(ip):
    a = ipaddress.ip_address(ip)
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved
            or a.is_unspecified or str(a) == "169.254.169.254")


def check(url):
    """Raise BlockedURL unless url is http(s) to a public host. Returns the parsed URL."""
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise BlockedURL("only http and https URLs can be fetched")
    if u.username or u.password:
        raise BlockedURL("URLs with credentials are not fetched")
    if config.ALLOW_PRIVATE_NETWORKS:
        return u
    host = u.hostname
    if host.lower() in ("localhost",) or host.lower().endswith((".local", ".internal", ".localhost")):
        raise BlockedURL(f"{host} is not a public address")
    hit = _seen.get(host)
    if hit and hit[0] > time.time():
        if hit[1]:
            raise BlockedURL(hit[1])
        return u
    reason = None
    try:
        infos = socket.getaddrinfo(host, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        if any(_bad_ip(info[4][0]) for info in infos):
            reason = f"{host} resolves to a non-public address"
    except socket.gaierror:
        raise BlockedURL(f"could not resolve {host}")
    if len(_seen) > 5000:
        _seen.clear()
    _seen[host] = (time.time() + 60, reason)
    if reason:
        raise BlockedURL(reason)
    return u


_seen = {}  # host -> (expires, refusal reason or None): one DNS check per host per minute
