"""Small Streamable HTTP MCP client for one administrator-approved read per grant.

No redirects, browser cookies, execution of server instructions, roots, sampling
or arbitrary method calls. A connector can only read its immutable target.
"""

import http.client
import json
import re
import ssl
import time
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator

from .model_gateway import Strict
from .public_http import DirectHTTPS, RemoteFailure, parse, safe_url

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX = 512 * 1024
SESSION = re.compile(r"^[\x21-\x7e]{1,500}$")


class Link(Strict):
    endpoint: str = Field(max_length=500)
    key: SecretStr = Field(default=SecretStr(""))
    kind: Literal["resource", "tool"]
    target: str = Field(min_length=1, max_length=600)
    arguments: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def exact(self):
        self.endpoint = safe_url(self.endpoint)
        token = self.key.get_secret_value()
        if token and (
            not re.fullmatch(r"[\x21-\x7e]{1,4096}", token)
            or token in self.target
            or token in self.endpoint
        ):
            raise ValueError("key")
        if self.kind == "resource":
            try:
                addr = urlsplit(self.target)
            except ValueError:
                raise ValueError("uri") from None
            if (
                self.arguments
                or addr.scheme not in {"https", "radar", "mcp", "resource"}
                or not addr.hostname
                or addr.username
                or addr.password
                or re.search(r"[\s\\\x00-\x1f]", self.target)
            ):
                raise ValueError("uri")
        elif not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", self.target):
            raise ValueError("tool")
        raw = json.dumps(self.arguments, ensure_ascii=False, allow_nan=False)
        if len(raw.encode()) > 4096 or (token and token in raw):
            raise ValueError("arguments")
        return self

    def wire(self):
        return {**self.model_dump(exclude={"key"}), "key": self.key.get_secret_value()}


def checked(body, ident):
    if (
        not isinstance(body, dict)
        or body.get("jsonrpc") != "2.0"
        or body.get("id") != ident
        or "method" in body
        or "error" in body
        or not isinstance(body.get("result"), dict)
    ):
        raise RemoteFailure("format")
    return body["result"]


def events(response, ident, deadline):
    size = 0
    fields = []
    while size <= MAX and time.monotonic() < deadline:
        line = response.readline(MAX - size + 1)
        size += len(line)
        if not line or size > MAX:
            break
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            fields.append(line[5:].lstrip(b" "))
        if not line and fields:
            body = parse(b"\n".join(fields))
            fields = []
            if (
                isinstance(body, dict)
                and "id" not in body
                and str(body.get("method", "")).startswith("notifications/")
            ):
                continue
            return checked(body, ident)
    raise RemoteFailure("format")


class Channel:
    def __init__(self, link: Link):
        self.address = urlsplit(link.endpoint)
        self.session = ""
        self.version = ""
        self.link = link
        self.n = 0
        self.deadline = time.monotonic() + 26

    def request(self, method, params=None, *, notify=False):
        self.n += 1
        if time.monotonic() > self.deadline or self.n > 5:
            raise RemoteFailure("network")
        key = self.link.key.get_secret_value()
        rpc = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        ident = f"r{self.n}"
        if not notify:
            rpc["id"] = ident
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Accept-Encoding": "identity",
            "User-Agent": "Tariff-Radar-MCP/1",
        }
        if self.session:
            headers["MCP-Session-Id"] = self.session
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        if key:
            headers["Authorization"] = "Bearer " + key
        conn = DirectHTTPS(
            self.address.hostname,
            self.address.port or 443,
            timeout=8,
            context=ssl.create_default_context(),
        )
        try:
            conn.request(
                "POST", self.address.path or "/", json.dumps(rpc).encode(), headers
            )
            response = conn.getresponse()
            if response.status in (401, 403):
                raise RemoteFailure("key")
            if notify and response.status == 202:
                return None
            if (
                response.status != 200
                or notify
                or response.getheader("Content-Encoding", "identity").lower()
                != "identity"
            ):
                raise RemoteFailure("provider")
            session = response.getheader("MCP-Session-Id")
            if session:
                if not SESSION.fullmatch(session) or (
                    method != "initialize" and session != self.session
                ):
                    raise RemoteFailure("format")
                self.session = session
            mime = response.getheader("Content-Type", "").split(";")[0].strip().lower()
            if mime == "text/event-stream":
                return events(response, ident, self.deadline)
            if mime != "application/json":
                raise RemoteFailure("format")
            raw = response.read(MAX + 1)
            if len(raw) > MAX:
                raise RemoteFailure("size")
            return checked(parse(raw), ident)
        except (http.client.HTTPException, OSError, UnicodeError):
            raise RemoteFailure("network") from None
        finally:
            conn.close()

    def start(self):
        init = self.request(
            "initialize",
            {
                "protocolVersion": VERSIONS[0],
                "capabilities": {},
                "clientInfo": {"name": "tariff-radar", "version": "0.8.0"},
            },
        )
        self.version = init.get("protocolVersion")
        required = "resources" if self.link.kind == "resource" else "tools"
        capabilities = init.get("capabilities")
        if (
            self.version not in VERSIONS
            or not isinstance(capabilities, dict)
            or required not in capabilities
        ):
            raise RemoteFailure("capabilities")
        self.request("notifications/initialized", notify=True)

    def extract(self):
        link = self.link
        if link.kind == "resource":
            result = self.request("resources/read", {"uri": link.target})
            items = result.get("contents", [])
            return [
                r["text"]
                for r in items
                if r.get("uri") == link.target
                and isinstance(r.get("text"), str)
                and not r.get("blob")
                and r.get("mimeType", "text/plain").split(";")[0]
                in {"application/json", "text/plain", "text/markdown", "text/csv"}
            ]
        listing = self.request("tools/list")
        rows = [r for r in listing.get("tools", []) if r.get("name") == link.target]
        if (
            len(rows) != 1
            or rows[0].get("annotations", {}).get("readOnlyHint") is not True
        ):
            raise RemoteFailure("tool")
        result = self.request(
            "tools/call", {"name": link.target, "arguments": link.arguments}
        )
        if result.get("isError"):
            raise RemoteFailure("tool")
        if isinstance(result.get("structuredContent"), dict):
            return [
                json.dumps(
                    result["structuredContent"], ensure_ascii=False, allow_nan=False
                )
            ]
        return [
            r["text"]
            for r in result.get("content", [])
            if r.get("type") == "text" and isinstance(r.get("text"), str)
        ]


def fetch(link):
    channel = Channel(link)
    try:
        channel.start()
        texts = channel.extract()
        if not texts or any(
            any(s and s in t for s in (link.key.get_secret_value(), channel.session))
            for t in texts
        ):
            raise RemoteFailure("format")
        items = [" ".join(t.split())[:1800] for t in texts[:6] if t.strip()]
        if not items:
            raise RemoteFailure("format")
        return items
    except RemoteFailure:
        raise
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
        raise RemoteFailure("format") from None
