"""Mundo e steps de preparação da T4 (spec 04 §7; plano T4-02).

Steps `Dado`/`Mas` que montam o cenário: CRAWLER_USER_AGENT, política de IP, DNS falso,
robots.txt, servidor simulado e variáveis de proxy. Os steps de ação e de verificação ficam
em cada `test_<assunto>.py` (T4-03 em diante).
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from pytest_bdd import given, parsers

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.enums import DnsStatus
from app.providers.http.ip_policy import IpPolicy
from app.providers.http.safe_fetcher import SafeHttpFetcher
from tests.conftest import Fakes
from tests.fixtures.t4.concorrencia import LockingRateLimits
from tests.fixtures.t4.rede import FakeNet, html, redirect, status
from tests.fixtures.t4.servidor import interpreta

FIXTURES_T4 = Path(__file__).parents[2] / "fixtures" / "t4"


@dataclass
class T4World:
    """Estado de um cenário da T4 (plano, "Arnês de teste")."""

    net: FakeNet
    fakes: Fakes
    settings: Settings
    fetcher_clock: FrozenClock
    ip_policy: IpPolicy = field(default_factory=IpPolicy)
    dns_ips: dict[str, tuple[str, ...]] = field(default_factory=dict)
    outcomes: list[Any] = field(default_factory=list)
    error: Exception | None = None
    crawl: Any = None
    real_sleeps: list[float] = field(default_factory=list)
    mark: int = 0
    _fetcher: SafeHttpFetcher | None = None

    def fetcher(self) -> SafeHttpFetcher:
        """Fetcher real sobre o transporte simulado; criado na primeira chamada."""
        if self._fetcher is None:
            self._fetcher = SafeHttpFetcher(
                dns=self.fakes.dns,
                rate_limits=self.fakes.rate_limits,
                settings=self.settings,
                clock=self.fetcher_clock,
                ip_policy=self.ip_policy,
                transport=self.net.transport(),
            )
        return self._fetcher


@pytest.fixture
def fakes(fakes: Fakes) -> Fakes:
    """Nos cenários da T4 a exclusão de verdade vale: `LockingRateLimits` (plano, T4-01)."""
    return dataclasses.replace(fakes, rate_limits=LockingRateLimits())


@pytest.fixture
def t4(
    clock: FrozenClock,
    settings: Settings,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
) -> T4World:
    world = T4World(
        net=FakeNet(clock),
        fakes=fakes,
        settings=settings,
        fetcher_clock=clock,
    )
    _troca_esperas_reais(world, monkeypatch)
    return world


def _troca_esperas_reais(world: T4World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Esperas reais não acontecem: cada espera > 0 é anotada em `real_sleeps`."""
    sono_assincrono = asyncio.sleep

    async def sleep_falso(delay: float, result: object = None) -> object:
        if delay > 0:
            world.real_sleeps.append(delay)
        return await sono_assincrono(0, result)

    def sleep_falso_sincrono(seconds: float) -> None:
        if seconds > 0:
            world.real_sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep_falso)
    monkeypatch.setattr(time, "sleep", sleep_falso_sincrono)


_RESPOSTAS_DNS = {
    "NXDOMAIN": DnsStatus.NXDOMAIN,
    "sem endereços": DnsStatus.NO_ADDRESS,
    "timeout": DnsStatus.TEMPORARY_ERROR,
}


@given(parsers.re(r'o CRAWLER_USER_AGENT "(?P<ua>[^"]*)"'))
def _dado_user_agent(ua: str, t4: T4World) -> None:
    t4.settings.crawler_user_agent = ua


@given("a política de IP de teste que aceita as faixas de documentação")
def _dado_politica_teste(t4: T4World) -> None:
    t4.ip_policy = IpPolicy(allow_documentation_ranges=True)


@given("a política de IP de produção")
def _dado_politica_producao(t4: T4World) -> None:
    t4.ip_policy = IpPolicy()


@given(parsers.re(r'o DNS falso resolve "(?P<host>[^"]*)" para (?P<ips>"[^"]*"(?: e "[^"]*")*)'))
def _dado_dns_resolve(host: str, ips: str, t4: T4World) -> None:
    enderecos = tuple(re.findall(r'"([^"]*)"', ips))
    t4.fakes.dns.add_host(host, enderecos)
    t4.dns_ips[host] = enderecos


@given(
    parsers.re(
        r'o DNS falso responde (?P<resposta>NXDOMAIN|sem endereços|timeout) para "(?P<host>[^"]*)"'
    )
)
def _dado_dns_responde(resposta: str, host: str, t4: T4World) -> None:
    t4.fakes.dns.set_host_status(host, _RESPOSTAS_DNS[resposta])


@given(
    parsers.re(
        r'o DNS falso responde "(?P<ip1>[^"]*)" na primeira consulta de "(?P<host>[^"]*)" '
        r'e "(?P<ip2>[^"]*)" nas seguintes'
    )
)
def _dado_dns_sequencia(ip1: str, host: str, ip2: str, t4: T4World) -> None:
    t4.fakes.dns.add_host_sequence(host, [(ip1,), (ip2,)])
    t4.dns_ips[host] = (ip1,)


@given("o robots.txt de todo host responde 404")
def _dado_robots_todo_host(t4: T4World) -> None:
    t4.net.robots(None, status(404, **{"Content-Type": "text/plain"}))


@given(
    parsers.re(
        r'o robots.txt de "(?P<host>[^"]*)" proíbe "(?P<caminho>[^"]*)" para todos os agentes'
    )
)
def _dado_robots_proibe(host: str, caminho: str, t4: T4World) -> None:
    corpo = f"User-agent: *\nDisallow: {caminho}\n"
    t4.net.robots(host, html(corpo, content_type="text/plain"))


@given(parsers.re(r'o robots.txt de "(?P<host>[^"]*)" responde (?P<codigo>\d{3})$'))
def _dado_robots_status(host: str, codigo: str, t4: T4World) -> None:
    t4.net.robots(host, status(int(codigo)))


@given(
    parsers.re(r'o robots.txt de "(?P<host>[^"]*)" responde 302 com Location "(?P<destino>[^"]*)"')
)
def _dado_robots_redireciona(host: str, destino: str, t4: T4World) -> None:
    t4.net.robots(host, redirect(destino, status=302))


@given(parsers.re(r'o robots.txt de "(?P<host>[^"]*)" é a fixture "(?P<nome>[^"]*)"'))
def _dado_robots_fixture(host: str, nome: str, t4: T4World) -> None:
    corpo = (FIXTURES_T4 / nome).read_text(encoding="utf-8")
    t4.net.robots(host, html(corpo, content_type="text/plain"))


@given(parsers.re(r'"(?P<origem>[^"]*)" redireciona para "(?P<destino>[^"]*)"'))
def _dado_redireciona(origem: str, destino: str, t4: T4World) -> None:
    partes = urlsplit(origem)
    host = partes.hostname or ""
    t4.net.serve(
        t4.dns_ips[host][0],
        host,
        redirect(destino, status=301),
        path=partes.path or "/",
        scheme=partes.scheme,
    )


@given(parsers.re(r'o servidor em "(?P<ip>[^"]*)" (?P<resto>.+)'))
def _dado_servidor(ip: str, resto: str, t4: T4World) -> None:
    interpreta(resto, ip, t4.net)


@given(parsers.re(r'o transporte informa que o endereço remoto da conexão é "(?P<ip>[^"]*)"'))
def _mas_endereco_remoto(ip: str, t4: T4World) -> None:
    t4.net.force_server_addr(ip)


@given(
    parsers.re(r'as variáveis de ambiente HTTP_PROXY e HTTPS_PROXY apontam para "(?P<url>[^"]*)"')
)
def _dado_proxy(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(nome, url)
        monkeypatch.setenv(nome.lower(), url)
