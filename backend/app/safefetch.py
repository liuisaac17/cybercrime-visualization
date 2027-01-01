"""Guards for fetching addresses that other people chose: feed items, redirects, linked article pages.

Such an address can point back into this computer or its network (a router's page, a database's web console), and this
program would fetch it and store what it read. `client()` is an httpx client that checks every request, including each
redirect hop, and `read_capped` reads an answer without unpacking more of it than asked for.

Refused: schemes other than http/https; "localhost"; loopback, private, link-local (169.254/16, fe80::/10), 0/8,
100.64/10, unique-local (fc00::/7) addresses and their IPv4-mapped forms, whether written as an address or reached
through a name. 198.18.0.0/15 is deliberately allowed: some VPN clients answer every name with it. ALLOW_PRIVATE_FETCH=1
turns the address check off, for someone who reads a feed bridge on their own network.

Limit of the check: a name is resolved here and again when the connection is made, so a server that changes its answer
between the two (DNS rebinding) is not stopped. A name that does not resolve here is left for the request itself to
fail (behind a proxy that resolves names, it is the proxy's to refuse)."""
from __future__ import annotations

import ipaddress
import os
import socket
import zlib

import httpx

from . import config  # noqa: F401 - loads .env, where ALLOW_PRIVATE_FETCH may be set

PRIVATE = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "::/128", "::1/128", "fc00::/7", "fe80::/10"))


class Refused(httpx.RequestError):
    """An httpx error, so code that already treats httpx.HTTPError as one failed link does the same here."""


def _private(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip in net for net in PRIVATE)


def _addresses(host: str, port: int) -> list[str]:
    try:
        ipaddress.ip_address(host.split("%")[0])
        return [host]
    except ValueError:
        pass
    try:                               # also reads the short forms of an address, such as 127.1 or 2130706433
        return [a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        return []


def check_request(request: httpx.Request) -> None:
    """httpx request hook: it runs before the first request and before every redirect is followed."""
    url = request.url
    if url.scheme not in ("http", "https"):
        raise Refused(f"refused: {url.scheme or 'no'} address, only http and https are fetched", request=request)
    if os.getenv("ALLOW_PRIVATE_FETCH") == "1":
        return
    host = url.raw_host.decode("ascii", "replace").lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or any(map(_private, _addresses(host, url.port or (443 if url.scheme == "https" else 80)))):
        raise Refused(f"refused: {host[:100]} is on this computer or its private network (see ALLOW_PRIVATE_FETCH in .env.example)",
                      request=request)


def drop_redirect_body(response: httpx.Response) -> None:
    """httpx response hook: a client following redirects reads each redirect's body in full first, which nobody needs
    and which can be a compression bomb. Only the Location header matters."""
    if response.has_redirect_location and not response.is_stream_consumed:
        response.stream.close()
        response.stream = httpx.ByteStream(b"")


def client(**kw) -> httpx.Client:
    """An httpx client for third-party addresses. It asks only for the encodings `read_capped` can unpack in bounds."""
    kw["headers"] = {"Accept-Encoding": "gzip, deflate", **kw.get("headers", {})}
    return httpx.Client(follow_redirects=True, event_hooks={"request": [check_request], "response": [drop_redirect_body]}, **kw)


def read_capped(r: httpx.Response, limit: int) -> bytes:
    """At most `limit` bytes of a streamed response's decoded body. httpx's own decoder unpacks each piece received
    completely (64 KB of gzip can be 60 MB, and more when encodings are stacked), so gzip and deflate are unpacked here
    with a ceiling. Any other encoding was not asked for and is not read."""
    if r.is_stream_consumed:                     # already in memory (a test's mock transport)
        return r.content[:limit]
    encoding = r.headers.get("content-encoding", "").strip().lower()
    if encoding not in ("", "identity", "gzip", "x-gzip", "deflate"):
        return b""
    unpack = zlib.decompressobj(zlib.MAX_WBITS | 32) if encoding not in ("", "identity") else None     # 32: gzip or zlib
    body = bytearray()
    for chunk in r.iter_raw():
        if unpack is None:
            body.extend(chunk)
        else:
            try:
                body.extend(unpack.decompress(chunk, limit - len(body)))
            except zlib.error as e:
                if encoding != "deflate" or body:
                    raise httpx.DecodingError(str(e), request=r.request) from None
                unpack = zlib.decompressobj(-zlib.MAX_WBITS)          # "deflate" sent without the zlib header
                body.extend(unpack.decompress(chunk, limit))
        if len(body) >= limit:
            break
    return bytes(body[:limit])
