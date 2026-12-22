"""R1-R14: SafeHttpFetcher, o PageFetcher que nunca confia na URL, no DNS nem no destino."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import ssl
import urllib.request
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from http.cookiejar import Cookie, CookiePolicy
from typing import Final
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import httpx

from app.core.clock import Clock
from app.core.settings import Settings
from app.domain.enums import DnsStatus, FetchStatus
from app.domain.models import FetchedPage
from app.domain.ports import DnsResolver, RateLimits
from app.providers.http.body import (
    HTML_MIME_TYPES,
    READ_CHUNK_BYTES,
    decode_body,
    parse_mime,
    read_limited,
)
from app.providers.http.codes import FETCH_STATUS_BY_CODE, FetchCode, FetchOutcome
from app.providers.http.headers import parse_retry_after, request_headers, validate_user_agent
from app.providers.http.html_worker import run_isolated
from app.providers.http.ip_policy import IpPolicy
from app.providers.http.needs_js import page_needs_js
from app.providers.http.pacing import HostPacer, exceeds_ceiling
from app.providers.http.robots import (
    ROBOTS_MAX_BYTES,
    RobotsCache,
    RobotsPolicy,
    policy_from_response,
    product_token,
    unavailable,
)
from app.providers.http.url_guard import MAX_URL_LENGTH, GuardedUrl, guard_url

logger = logging.getLogger(__name__)

# R12: o httpx loga em INFO "GET <url>" com caminho e query; o fetcher não deixa isso sair.
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

_REDIRECT_STATUSES: Final = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS: Final = 3
_MAX_CONTENT_TYPE_CHARS: Final = 255
_MAX_DECLARED_LENGTH_DIGITS: Final = 18


class _NoCookies(CookiePolicy):
    """R6/R9: nenhum cookie é aceito nem enviado, nem entre saltos da mesma chamada."""

    netscape = True
    rfc2965 = False
    hide_cookie2 = True

    def set_ok(self, cookie: Cookie, request: urllib.request.Request) -> bool:
        return False

    def return_ok(self, cookie: Cookie, request: urllib.request.Request) -> bool:
        return False

    def domain_return_ok(self, domain: str, request: urllib.request.Request) -> bool:
        return False

    def path_return_ok(self, path: str, request: urllib.request.Request) -> bool:
        return False


class _BudgetExceeded(Exception):
    """O prazo total de rede (R7) acabou."""


class _Budget:
    """`elapsed` de R7: só o trabalho de rede conta, nunca pausa nem espera de semáforo."""

    def __init__(self, clock: Clock, limit: float) -> None:
        self._clock = clock
        self._limit = limit
        self._spent = 0.0
        self._started: float | None = None

    @property
    def spent(self) -> float:
        return self._spent

    def over(self) -> bool:
        """Já passou do prazo (soma dos trechos de rede encerrados)?"""
        return self._spent > self._limit

    def expired(self) -> bool:
        live = 0.0 if self._started is None else self._clock.monotonic() - self._started
        return self._spent + live > self._limit

    @asynccontextmanager
    async def segment(self) -> AsyncIterator[None]:
        remaining = self._limit - self._spent
        if remaining <= 0:
            raise _BudgetExceeded
        start = self._clock.monotonic()
        self._started = start
        try:
            async with asyncio.timeout(remaining):
                yield
        finally:
            self._spent += self._clock.monotonic() - start
            self._started = None


@dataclass(slots=True)
class _Call:
    """Estado de uma chamada de `fetch`: cliente, IPs fixados (R4) e prazo (R7)."""

    client: httpx.AsyncClient
    budget: _Budget
    user_agent: str
    pins: dict[str, str] = field(default_factory=dict)
    mismatched: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class _Exchange:
    """Resultado de uma requisição. O corpo só existe em sucesso e nunca é logado."""

    code: FetchCode | None = None
    http_status: int | None = None
    content_type: str | None = None
    retry_after: float | None = None
    location: str | None = None
    body: bytes | None = None


def _redact_url(url: str) -> str:
    """URL sem `userinfo`; se `guard_url` a recusa, só `esquema://host` (ou ""). Nunca levanta."""
    try:
        if isinstance(guard_url(url), GuardedUrl):
            parts = urlsplit(url)
            return urlunsplit(parts)[:MAX_URL_LENGTH]
        parts = urlsplit(url)
        host = parts.hostname
        if not parts.scheme or not host:
            return ""
        return f"{parts.scheme}://{host}"[:MAX_URL_LENGTH]
    except (ValueError, UnicodeError):
        return ""


def _next_url(current: str, location: str) -> str:
    """R6: Location resolvida contra a URL lógica (com o nome), sem fragmento."""
    try:
        return urldefrag(urljoin(current, location))[0]
    except ValueError:
        return ""  # vira INVALID_URL em guard_url


def _ip_equal(a: str, b: str) -> bool:
    try:
        return ipaddress.ip_address(a) == ipaddress.ip_address(b)
    except ValueError:
        return False


def _has_ssl_cause(error: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if isinstance(current, ssl.SSLError | ssl.CertificateError):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


def _map_http_error(error: httpx.HTTPError) -> FetchCode:
    if isinstance(error, httpx.TimeoutException):
        return FetchCode.TIMEOUT
    if isinstance(error, httpx.ConnectError):
        return FetchCode.TLS_ERROR if _has_ssl_cause(error) else FetchCode.CONNECT_ERROR
    return FetchCode.PROTOCOL_ERROR


class SafeHttpFetcher:
    def __init__(
        self,
        *,
        dns: DnsResolver,
        rate_limits: RateLimits,
        settings: Settings,
        clock: Clock,
        ip_policy: IpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._dns = dns
        self._rate_limits = rate_limits
        self._settings = settings
        self._clock = clock
        self._ip_policy = ip_policy if ip_policy is not None else IpPolicy()
        self._injected_transport = transport
        self._robots_cache = RobotsCache()
        self._pacer = HostPacer()

    async def fetch(self, url: str) -> FetchedPage:
        return (await self.fetch_detailed(url)).page

    async def fetch_detailed(self, url: str) -> FetchOutcome:
        user_agent = validate_user_agent(self._settings.crawler_user_agent)  # passo 0
        budget = _Budget(self._clock, self._settings.crawl_timeout_seconds)
        async with self._new_client() as client:
            call = _Call(client=client, budget=budget, user_agent=user_agent)
            return await self._run(call, url)

    async def robots_policy(self, origin: str) -> RobotsPolicy:
        user_agent = validate_user_agent(self._settings.crawler_user_agent)
        guarded = guard_url(origin)
        if isinstance(guarded, FetchCode):
            return unavailable()
        budget = _Budget(self._clock, self._settings.crawl_timeout_seconds)
        async with self._new_client() as client:
            call = _Call(client=client, budget=budget, user_agent=user_agent)
            ip = await self._resolve(call, guarded.host)
            if isinstance(ip, FetchCode):
                return unavailable()
            return await self._robots(call, guarded, ip)

    # --- montagem -------------------------------------------------------------------------------

    def _new_client(self) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            http2=False,
            verify=True,
            limits=httpx.Limits(max_keepalive_connections=0),
            timeout=httpx.Timeout(self._settings.crawl_timeout_seconds),
            transport=self._injected_transport,
        )
        client.cookies.jar.set_policy(_NoCookies())
        return client

    async def _finish(
        self,
        call: _Call,
        requested: str,
        final: str,
        code: FetchCode | None,
        *,
        hop: int,
        guarded: GuardedUrl | None,
        ex: _Exchange,
    ) -> FetchOutcome:
        """Monta o resultado e loga o salto (R12: nunca caminho, query, corpo nem Location)."""
        text = decode_body(ex.body or b"", ex.content_type) if code is None else None
        status = FetchStatus.OK if code is None else FETCH_STATUS_BY_CODE[code]
        # R29: parse de HTML de terceiros num processo filho; estouro = não depende de JS.
        needs_js = (
            await run_isolated(page_needs_js, text, default=False) if text is not None else False
        )
        page = FetchedPage(
            requested_url=_redact_url(requested),
            final_url=_redact_url(final),
            status=status,
            http_status=ex.http_status,
            content_type=ex.content_type,
            text=text,
            fetched_at=self._clock.now(),
            retry_after_seconds=ex.retry_after,
            needs_js=needs_js,
        )
        logger.info(
            "fetch.hop",
            extra={
                "host": guarded.host if guarded is not None else None,
                "scheme": guarded.scheme if guarded is not None else None,
                "hop": hop,
                "http_status": ex.http_status,
                "fetch_status": status.value,
                "fetch_code": code.value if code is not None else None,
                "bytes_read": len(ex.body) if ex.body is not None else 0,
                "elapsed_ms": int(call.budget.spent * 1000),
            },
        )
        return FetchOutcome(page=page, code=code, hop=hop)

    # --- fluxo ----------------------------------------------------------------------------------

    async def _run(self, call: _Call, url: str) -> FetchOutcome:
        hop = 0
        current = url
        while True:
            guarded = guard_url(current)  # passo 1 (e R6: cada salto passa por R1 a R5)
            if isinstance(guarded, FetchCode):
                return await self._finish(
                    call, url, current, guarded, hop=hop, guarded=None, ex=_Exchange()
                )
            logical = f"{guarded.scheme}://{guarded.host}{guarded.path_and_query}"
            ip = await self._resolve(call, guarded.host)  # passo 2
            if isinstance(ip, FetchCode):
                return await self._finish(
                    call, url, logical, ip, hop=hop, guarded=guarded, ex=_Exchange()
                )
            policy = await self._robots(call, guarded, ip)  # passo 3
            if guarded.host in call.mismatched:
                return await self._finish(  # R5: nada vai à conexão que terminou em outro IP
                    call,
                    url,
                    logical,
                    FetchCode.ADDRESS_MISMATCH,
                    hop=hop,
                    guarded=guarded,
                    ex=_Exchange(),
                )
            if policy.status == "UNAVAILABLE":
                return await self._finish(
                    call,
                    url,
                    logical,
                    FetchCode.ROBOTS_UNAVAILABLE,
                    hop=hop,
                    guarded=guarded,
                    ex=_Exchange(),
                )
            if not policy.allows(logical):
                return await self._finish(
                    call,
                    url,
                    logical,
                    FetchCode.ROBOTS_DISALLOWED,
                    hop=hop,
                    guarded=guarded,
                    ex=_Exchange(),
                )
            if exceeds_ceiling(policy.crawl_delay) and guarded.path_and_query != "/":
                return await self._finish(  # passo 3b: só a raiz da origem é servida
                    call,
                    url,
                    logical,
                    FetchCode.ROBOTS_DELAY_EXCEEDED,
                    hop=hop,
                    guarded=guarded,
                    ex=_Exchange(),
                )
            ex = await self._exchange(
                call, guarded, ip, robots=False, crawl_delay=policy.crawl_delay
            )  # passos 4 a 10
            if guarded.host in call.mismatched:
                ex = _Exchange(code=FetchCode.ADDRESS_MISMATCH, http_status=ex.http_status)
            if ex.code is not None or ex.location is None:
                return await self._finish(
                    call, url, logical, ex.code, hop=hop, guarded=guarded, ex=ex
                )
            hop += 1  # passo 7
            if hop > MAX_REDIRECTS:
                return await self._finish(
                    call,
                    url,
                    logical,
                    FetchCode.TOO_MANY_REDIRECTS,
                    hop=hop,
                    guarded=guarded,
                    ex=_Exchange(),
                )
            current = _next_url(logical, ex.location)

    async def _resolve(self, call: _Call, host: str) -> str | FetchCode:
        """R4: uma consulta DNS por host por chamada; o IP validado fica fixado."""
        pinned = call.pins.get(host)
        if pinned is not None:
            return pinned
        try:
            async with call.budget.segment():
                resolution = await self._dns.resolve_host(host)
        except (_BudgetExceeded, TimeoutError):
            return FetchCode.TIMEOUT
        except Exception:
            return FetchCode.DNS_ERROR
        if resolution.status is DnsStatus.TEMPORARY_ERROR:
            return FetchCode.DNS_ERROR
        if resolution.status is not DnsStatus.RESOLVES or not resolution.addresses:
            return FetchCode.DNS_NOT_FOUND
        chosen = self._ip_policy.choose(resolution.addresses)
        if chosen is None:
            return FetchCode.ADDRESS_BLOCKED
        call.pins[host] = chosen
        return chosen

    async def _robots(self, call: _Call, guarded: GuardedUrl, ip: str) -> RobotsPolicy:
        """R13: política da origem, do cache ou do GET /robots.txt pelo mesmo caminho seguro."""
        origin = f"{guarded.scheme}://{guarded.host}"
        cached = self._robots_cache.get(origin, now=self._clock.now())
        if cached is not None:
            return cached
        policy = await self._fetch_robots(call, guarded, ip)
        if guarded.host in call.mismatched:
            # Conexão do robots.txt terminou em outro IP: o corpo não foi lido, nada é guardado
            # e a página da origem não passa (ver `_run`).
            return unavailable()
        self._robots_cache.put(origin, policy, now=self._clock.now())
        return policy

    async def _fetch_robots(self, call: _Call, guarded: GuardedUrl, ip: str) -> RobotsPolicy:
        """Redirecionamento do próprio robots.txt: R1-R5 no destino, sem o robots dele (DP7)."""
        target = replace(guarded, path_and_query="/robots.txt")
        target_ip = ip
        redirects = 0
        while True:
            ex = await self._exchange(call, target, target_ip, robots=True)
            if ex.code is FetchCode.ADDRESS_MISMATCH:
                call.mismatched.add(guarded.host)
            if ex.code is not None:
                return unavailable()
            if ex.location is None:
                text = decode_body(ex.body or b"", ex.content_type)
                return policy_from_response(
                    http_status=ex.http_status or 0,
                    content_type=ex.content_type,
                    text=text,
                    agent=product_token(call.user_agent),
                )
            redirects += 1
            if redirects > MAX_REDIRECTS:
                return unavailable()
            nxt = guard_url(
                _next_url(f"{target.scheme}://{target.host}{target.path_and_query}", ex.location)
            )
            if isinstance(nxt, FetchCode):
                return unavailable()
            nxt_ip = await self._resolve(call, nxt.host)
            if isinstance(nxt_ip, FetchCode):
                return unavailable()
            target, target_ip = nxt, nxt_ip

    async def _exchange(
        self,
        call: _Call,
        guarded: GuardedUrl,
        ip: str,
        *,
        robots: bool,
        crawl_delay: float = 0.0,
    ) -> _Exchange:
        """Uma requisição: semáforo do host (R11), pausa (R14), GET ao IP fixado (R5) e leitura."""
        host = guarded.host
        async with self._rate_limits.host(host):
            wait = self._pacer.wait_seconds(host, crawl_delay, now=self._clock.now())
            if wait > 0:
                await self._clock.sleep(wait)  # fora do prazo de rede (D4-2): um sleep, sem laço
            try:
                async with call.budget.segment():
                    result = await self._send_and_read(call, guarded, ip, robots=robots)
                if result.code is None and call.budget.over():
                    return replace(result, code=FetchCode.TIMEOUT, body=None, location=None)
                return result
            except (_BudgetExceeded, TimeoutError):
                return _Exchange(code=FetchCode.TIMEOUT)
            except httpx.HTTPError as error:  # a mensagem original pode conter URL: descartada
                return _Exchange(code=_map_http_error(error))
            except (httpx.InvalidURL, UnicodeError):
                return _Exchange(code=FetchCode.PROTOCOL_ERROR)
            finally:
                self._pacer.mark(host, now=self._clock.now())

    async def _send_and_read(
        self, call: _Call, guarded: GuardedUrl, ip: str, *, robots: bool
    ) -> _Exchange:
        ip_literal = f"[{ip}]" if ":" in ip else ip
        request = call.client.build_request(
            "GET",
            f"{guarded.scheme}://{ip_literal}{guarded.path_and_query}",
            headers=request_headers(call.user_agent, guarded.host, robots=robots),
            extensions={"sni_hostname": guarded.host},
        )
        response = await call.client.send(request, stream=True, follow_redirects=False)
        try:
            return await self._inspect(call, response, ip, robots=robots)
        finally:
            await response.aclose()

    async def _inspect(
        self, call: _Call, response: httpx.Response, ip: str, *, robots: bool
    ) -> _Exchange:
        content_type = response.headers.get("content-type")
        if content_type is not None:
            content_type = content_type[:_MAX_CONTENT_TYPE_CHARS]
        base = _Exchange(
            http_status=response.status_code,
            content_type=content_type,
            retry_after=parse_retry_after(
                response.headers.get("retry-after"), now=self._clock.now()
            ),
        )
        stream = response.extensions.get("network_stream")
        remote = stream.get_extra_info("server_addr") if stream is not None else None
        if remote is not None and not _ip_equal(str(remote[0]), ip):
            return replace(base, code=FetchCode.ADDRESS_MISMATCH)
        location = response.headers.get("location", "").strip()
        if response.status_code in _REDIRECT_STATUSES and location:
            return replace(base, location=location)
        if not 200 <= response.status_code < 300:
            # no robots.txt o status decide a política; na página, é falha (R10)
            return base if robots else replace(base, code=FetchCode.HTTP_STATUS)
        if not robots and parse_mime(content_type) not in HTML_MIME_TYPES:
            return replace(base, code=FetchCode.MIME_NOT_ALLOWED)
        max_bytes = ROBOTS_MAX_BYTES if robots else self._settings.crawl_max_response_bytes
        declared = response.headers.get("content-length", "")
        if (
            declared.isascii()
            and declared.isdigit()
            and (len(declared) > _MAX_DECLARED_LENGTH_DIGITS or int(declared) > max_bytes)
        ):
            return replace(base, code=FetchCode.RESPONSE_TOO_LARGE)
        data = await read_limited(
            response.aiter_raw(READ_CHUNK_BYTES),
            content_encoding=response.headers.get("content-encoding"),
            max_bytes=max_bytes,
            expired=call.budget.expired,
        )
        if isinstance(data, FetchCode):
            return replace(base, code=data)
        return replace(base, body=data)
