"""Rede falsa da T4: transporte em memória que registra o que recebe."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field

import httpx

from app.core.clock import FrozenClock


@dataclass
class Sent:
    method: str
    scheme: str
    ip: str
    host: str
    path: str
    headers: dict[str, str]
    extensions: dict[str, object]
    started_at: float
    ended_at: float | None = None
    body_started: bool = False
    body_bytes: int = 0

    @property
    def url(self) -> str:
        return f"{self.scheme}://{self.ip}{self.path}"


@dataclass
class Reply:
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    chunks: Sequence[bytes] = ()
    seconds_per_chunk: float = 0.0
    seconds_before: float = 0.0
    server_addr: tuple[str, int] | None = None
    raises: BaseException | None = None


def _headers(extra: dict[str, str]) -> dict[str, str]:
    return {k.replace("_", "-").lower(): v for k, v in extra.items()}


def html(
    text: str = "<html><body><p>ok</p></body></html>",
    *,
    status: int = 200,
    content_type: str | None = "text/html; charset=utf-8",
    **headers: str,
) -> Reply:
    hdrs = _headers(headers)
    if content_type is not None:
        hdrs["content-type"] = content_type
    return Reply(status=status, headers=hdrs, chunks=(text.encode("utf-8"),))


def redirect(location: str, *, status: int = 302, **headers: str) -> Reply:
    return Reply(status=status, headers={**_headers(headers), "location": location})


def status(code: int, **headers: str) -> Reply:
    return Reply(status=code, headers=_headers(headers))


class _NetworkStream:
    def __init__(self, server_addr: tuple[str, int]) -> None:
        self._addr = server_addr

    def get_extra_info(self, info: str) -> object:
        return self._addr if info == "server_addr" else None


class _Stream(httpx.AsyncByteStream):
    def __init__(self, net: FakeNet, sent: Sent, reply: Reply) -> None:
        self._net = net
        self._sent = sent
        self._reply = reply
        self._done = False

    def _finish(self) -> None:
        if not self._done:
            self._done = True
            self._sent.ended_at = self._net.clock.monotonic()
            self._net._in_flight[self._sent.host] -= 1

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self._sent.body_started = True
        try:
            for chunk in self._reply.chunks:
                if self._reply.seconds_per_chunk:
                    self._net.clock.advance(self._reply.seconds_per_chunk)
                self._sent.body_bytes += len(chunk)
                yield chunk
                await asyncio.sleep(0)
        finally:
            self._finish()

    async def aclose(self) -> None:
        self._finish()


@dataclass
class _Route:
    ip: str
    host: str
    path: str | None
    scheme: str | None
    reply: Reply
    order: int


class FakeNet:
    def __init__(self, clock: FrozenClock) -> None:
        self.clock = clock
        self.sent: list[Sent] = []
        self.max_in_flight: dict[str, int] = {}
        self._in_flight: dict[str, int] = {}
        self._routes: list[_Route] = []
        self._robots: dict[str | None, Reply] = {}
        self._forced_addr: str | None = None

    def serve(
        self,
        ip: str,
        host: str,
        reply: Reply,
        *,
        path: str | None = None,
        scheme: str | None = None,
    ) -> None:
        self._routes.append(_Route(ip, host, path, scheme, reply, len(self._routes)))

    def mirror_host(self, ip: str, source: str, target: str) -> None:
        """Serve em `target` (mesmo IP) as rotas que `source` já tem; as futuras não copiam."""
        for rota in [r for r in self._routes if r.ip == ip and r.host == source]:
            self.serve(ip, target, rota.reply, path=rota.path, scheme=rota.scheme)

    def robots(self, host: str | None, reply: Reply) -> None:
        self._robots[host] = reply

    def force_server_addr(self, ip: str) -> None:
        self._forced_addr = ip

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def pages(self) -> list[Sent]:
        return [s for s in self.sent if s.path.split("?", 1)[0] != "/robots.txt"]

    def _pick(self, ip: str, host: str, path: str, scheme: str) -> Reply | None:
        if path == "/robots.txt":
            if host in self._robots:
                return self._robots[host]
            if None in self._robots:
                return self._robots[None]
            return Reply(status=404, headers={"content-type": "text/plain"})
        fits = [
            r
            for r in self._routes
            if r.ip == ip
            and r.host == host
            and (r.path is None or r.path == path)
            and (r.scheme is None or r.scheme == scheme)
        ]
        if not fits:
            return None
        best = max(fits, key=lambda r: (r.scheme is not None, r.path is not None, r.order))
        return best.reply

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.decode("ascii")
        host = request.headers.get("host", request.url.host)
        sent = Sent(
            method=request.method,
            scheme=request.url.scheme,
            ip=request.url.host,
            host=host,
            path=raw,
            headers={k.lower(): v for k, v in request.headers.items()},
            extensions=dict(request.extensions),
            started_at=self.clock.monotonic(),
        )
        self.sent.append(sent)
        reply = self._pick(sent.ip, host, raw.split("?", 1)[0], sent.scheme)
        if reply is None:
            sent.ended_at = self.clock.monotonic()
            raise httpx.ConnectError("sem rota", request=request)
        if reply.raises is not None:
            sent.ended_at = self.clock.monotonic()
            raise reply.raises
        self._in_flight[host] = self._in_flight.get(host, 0) + 1
        self.max_in_flight[host] = max(self.max_in_flight.get(host, 0), self._in_flight[host])
        if reply.seconds_before:
            self.clock.advance(reply.seconds_before)
        addr = reply.server_addr
        if self._forced_addr is not None:
            addr = (self._forced_addr, 443 if sent.scheme == "https" else 80)
        extensions: dict[str, object] = {}
        if addr is not None:
            extensions["network_stream"] = _NetworkStream(addr)
        return httpx.Response(
            reply.status,
            headers=reply.headers,
            stream=_Stream(self, sent, reply),
            extensions=extensions,
        )
