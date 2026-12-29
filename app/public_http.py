"""Small stateless JSON transport for administrator-specified public HTTPS services."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
from urllib.parse import urlsplit

MAX_RESPONSE = 1_048_576


class RemoteFailure(ValueError):
    """Only stable error codes can leave the provider boundary."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def safe_url(raw):
    if (
        not isinstance(raw, str)
        or len(raw) > 500
        or not raw.isascii()
        or re.search(r"[\s\\%?#\x00-\x1f\x7f]", raw)
    ):
        raise RemoteFailure("address")
    try:
        u = urlsplit(raw)
        host = u.hostname or ""
        if (
            u.scheme != "https"
            or not re.fullmatch(r"[a-zA-Z0-9.\-]+(?::[0-9]{1,5})?", u.netloc)
            or u.port == 0
            or "." not in host
            or any(
                not re.fullmatch(
                    r"[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?", part
                )
                for part in host.split(".")
            )
            or host.endswith((".local", ".localhost", ".internal", ".home.arpa"))
            or not re.fullmatch(r"[/0-9A-Za-z_.~-]*", u.path)
            or any(i in (".", "..") for i in u.path.split("/"))
        ):
            raise RemoteFailure("address")
        return (
            "https://"
            + host
            + (":" + str(u.port) if u.port and u.port != 443 else "")
            + u.path.rstrip("/")
        )
    except (ValueError, UnicodeError):
        raise RemoteFailure("address") from None


def resolve(host, port):
    try:
        rows = socket.getaddrinfo(
            host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except (OSError, UnicodeError):
        raise RemoteFailure("network") from None
    if not rows:
        raise RemoteFailure("network")
    for _, _, _, _, addr in rows:
        ip = ipaddress.ip_address(addr[0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or (
                ip.version == 6
                and (
                    ip.ipv4_mapped
                    or ip.sixtofour
                    or ip.teredo
                    or ip in ipaddress.ip_network("64:ff9b::/96")
                )
            )
        ):
            raise RemoteFailure("address")
    return rows


class DirectHTTPS(http.client.HTTPSConnection):
    """Send SNI and validate certificates for the name, connect to a checked address."""

    def connect(self):
        candidates = resolve(self.host, self.port)
        for family, kind, proto, _, addr in candidates[:3]:
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(min(self.timeout, 5))
                sock.connect(addr)
            except OSError:
                sock.close()
                continue
            try:
                sock.settimeout(self.timeout)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
            except Exception:
                sock.close()
                raise
            return
        raise RemoteFailure("network")


def unique(pairs):
    obj = {}
    for key, val in pairs:
        if key in obj:
            raise RemoteFailure("format")
        obj[key] = val
    return obj


def invalid_number(_):
    raise RemoteFailure("format")


def parse(text):
    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=invalid_number)
    except (TypeError, ValueError, RecursionError):
        raise RemoteFailure("format") from None


def post_json(url, token, payload, *, timeout=25):
    target = urlsplit(safe_url(url))
    if token and not re.fullmatch(r"[\x21-\x7e]{1,4096}", token):
        raise RemoteFailure("key")
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
    if len(data) > MAX_RESPONSE:
        raise RemoteFailure("size")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
        "User-Agent": "Radar-Agent/1",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    conn = DirectHTTPS(
        target.hostname,
        target.port or 443,
        timeout=timeout,
        context=ssl.create_default_context(),
    )
    try:
        conn.request("POST", target.path or "/", data, headers)
        response = conn.getresponse()
        if response.status in (401, 403):
            raise RemoteFailure("key")
        if response.status == 429:
            raise RemoteFailure("quota")
        if response.status == 404:
            raise RemoteFailure("missing")
        if response.status in (400, 422):
            raise RemoteFailure("capabilities")
        if response.status != 200:
            raise RemoteFailure("network")
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise RemoteFailure("format")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise RemoteFailure("size")
        body = parse(raw)
        if not isinstance(body, dict):
            raise RemoteFailure("format")
        return body
    except (ssl.SSLError, OSError, http.client.HTTPException):
        raise RemoteFailure("network") from None
    finally:
        conn.close()
