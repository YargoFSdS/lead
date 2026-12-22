"""Cenários de `limites_de_taxa.feature` (plano T7-03; spec 07 §7.7; R19, R20, R25).

Sem banco e sem `t7.deps`: o limitador é o `InMemoryRateLimits` real, com o `FrozenClock` do teste.
As tarefas são corrotinas que anotam entrada e saída. "ocupa" e "ficam dentro" seguram a passagem
num `asyncio.Event` até o step de liberação; "passa sem esperar" cede a vez no máximo 5 vezes.
"""

from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from app.core.clock import FrozenClock
from app.domain.constants import (
    DEFAULT_PROVIDER_LIMIT,
    RATE_LIMIT_MAX_HOSTS,
    RETRY_AFTER_MAX_SECONDS,
    ProviderLimit,
)
from app.worker.limits import InMemoryRateLimits

scenarios("t7/limites_de_taxa.feature")

LIMITE_TEMPO_REAL_SEGUNDOS = 1.0
CEDIDAS_ATE_PASSAR = 5
VOLTAS_MAXIMAS = 1_000
TOTAL_DE_USOS = 1_000


@dataclass(eq=False)
class _Passagem:
    """Uma tarefa que pede passagem (host, provedor ou chave exclusiva)."""

    rotulo: str
    soltar: asyncio.Event | None = None
    slept_no_inicio: int = 0
    task: asyncio.Task[None] | None = None
    entrou: list[float] = field(default_factory=list)  # instante monotonic da entrada
    saiu: list[float] = field(default_factory=list)  # instante monotonic da saída


@dataclass
class _Cenario:
    """Estado de um cenário de limites: configuração, limitador e tarefas criadas."""

    clock: FrozenClock
    inicio_real: float
    provedores: dict[str, ProviderLimit] = field(default_factory=dict)
    max_hosts: int = RATE_LIMIT_MAX_HOSTS
    _limitador: InMemoryRateLimits | None = field(default=None, repr=False)
    passagens: list[_Passagem] = field(default_factory=list)
    dentro: dict[str, int] = field(default_factory=dict)
    max_dentro: dict[str, int] = field(default_factory=dict)
    grupo: list[_Passagem] = field(default_factory=list)
    ultima: _Passagem | None = None
    ocupante: _Passagem | None = None

    def limites(self) -> InMemoryRateLimits:
        """Cria o limitador na primeira chamada, depois das configurações do Dado."""
        if self._limitador is None:
            self._limitador = InMemoryRateLimits(
                clock=self.clock,
                provider_limits=self.provedores,
                max_hosts=self.max_hosts,
            )
        return self._limitador

    def limite_de(self, provedor: str) -> ProviderLimit:
        return self.provedores.get(provedor, DEFAULT_PROVIDER_LIMIT)

    def entra(self, rotulo: str) -> None:
        self.dentro[rotulo] = self.dentro.get(rotulo, 0) + 1
        self.max_dentro[rotulo] = max(self.max_dentro.get(rotulo, 0), self.dentro[rotulo])

    def sai(self, rotulo: str) -> None:
        self.dentro[rotulo] -= 1


@pytest.fixture
def lim(clock: FrozenClock, run: Callable[..., Any]) -> Iterator[_Cenario]:
    cenario = _Cenario(clock=clock, inicio_real=time.perf_counter())
    try:
        yield cenario
    finally:
        run(_limpa(cenario))


async def _limpa(est: _Cenario) -> None:
    """Solta as passagens presas, cancela o que sobrou e aguarda as tarefas."""
    for passagem in est.passagens:
        if passagem.soltar is not None:
            passagem.soltar.set()
    pendentes = [p.task for p in est.passagens if p.task is not None and not p.task.done()]
    for task in pendentes:
        task.cancel()
    await asyncio.gather(*pendentes, return_exceptions=True)


# ---------------------------------------------------------------------------------------------
# ajudantes assíncronos (rodam no laço único, pela fixture `run`)


async def _passa(
    est: _Cenario,
    passagem: _Passagem,
    cm: AbstractAsyncContextManager[None],
    *,
    falha: bool,
) -> None:
    async with cm:
        passagem.entrou.append(est.clock.monotonic())
        est.entra(passagem.rotulo)
        try:
            if passagem.soltar is None:
                await asyncio.sleep(0)
            else:
                await passagem.soltar.wait()
            if falha:
                raise RuntimeError("falha de propósito do teste")
        finally:
            est.sai(passagem.rotulo)
            passagem.saiu.append(est.clock.monotonic())


async def _inicia(
    est: _Cenario,
    cm: AbstractAsyncContextManager[None],
    rotulo: str,
    *,
    soltar: asyncio.Event | None = None,
    falha: bool = False,
) -> _Passagem:
    passagem = _Passagem(rotulo=rotulo, soltar=soltar, slept_no_inicio=len(est.clock.slept))
    passagem.task = asyncio.create_task(_passa(est, passagem, cm, falha=falha))
    est.passagens.append(passagem)
    est.ultima = passagem
    return passagem


def _tarefa(passagem: _Passagem) -> asyncio.Task[None]:
    assert passagem.task is not None
    return passagem.task


async def _cede(vezes: int) -> None:
    for _ in range(vezes):
        await asyncio.sleep(0)


async def _espera_ate(condicao: Callable[[], bool]) -> None:
    for _ in range(VOLTAS_MAXIMAS):
        if condicao():
            return
        await asyncio.sleep(0)
    raise AssertionError("a condição não ficou verdadeira")


async def _simultaneas(
    est: _Cenario,
    n: int,
    cm_fn: Callable[[], AbstractAsyncContextManager[None]],
    rotulo: str,
) -> None:
    grupo = [await _inicia(est, cm_fn(), rotulo) for _ in range(n)]
    est.grupo = grupo
    await asyncio.gather(*(_tarefa(p) for p in grupo), return_exceptions=True)


async def _ficam_dentro(
    est: _Cenario,
    n: int,
    cm_fn: Callable[[], AbstractAsyncContextManager[None]],
    rotulo: str,
    alvo: int,
) -> None:
    """Segura as passagens dentro até o limite ser atingido e um pouco mais."""
    soltar = asyncio.Event()
    grupo = [await _inicia(est, cm_fn(), rotulo, soltar=soltar) for _ in range(n)]
    est.grupo = grupo
    await _espera_ate(lambda: est.dentro.get(rotulo, 0) == alvo)
    await _cede(20)
    soltar.set()
    await asyncio.gather(*(_tarefa(p) for p in grupo), return_exceptions=True)


async def _uma(
    est: _Cenario,
    cm_fn: Callable[[], AbstractAsyncContextManager[None]],
    rotulo: str,
) -> None:
    passagem = await _inicia(est, cm_fn(), rotulo)
    await _tarefa(passagem)


async def _ocupa(
    est: _Cenario,
    cm_fn: Callable[[], AbstractAsyncContextManager[None]],
    rotulo: str,
) -> None:
    passagem = await _inicia(est, cm_fn(), rotulo, soltar=asyncio.Event())
    est.ocupante = passagem
    await _espera_ate(lambda: bool(passagem.entrou))


async def _termina_com_erro(
    est: _Cenario,
    cm_fn: Callable[[], AbstractAsyncContextManager[None]],
    rotulo: str,
) -> None:
    passagem = await _inicia(est, cm_fn(), rotulo, falha=True)
    await asyncio.gather(_tarefa(passagem), return_exceptions=True)


async def _pede_e_cede(
    est: _Cenario,
    cm_fn: Callable[[], AbstractAsyncContextManager[None]],
    rotulo: str,
) -> None:
    await _inicia(est, cm_fn(), rotulo)
    await _cede(CEDIDAS_ATE_PASSAR)


async def _usa_um_por_um(
    n: int,
    cm_fn: Callable[[int], AbstractAsyncContextManager[None]],
) -> None:
    for i in range(n):
        async with cm_fn(i):
            pass


def _ultima(est: _Cenario) -> _Passagem:
    assert est.ultima is not None, "nenhuma tarefa foi criada no cenário"
    return est.ultima


def _primeira_entrada(passagem: _Passagem) -> float:
    assert passagem.entrou, "a tarefa não passou"
    return passagem.entrou[0]


def _entradas_do_grupo(est: _Cenario) -> list[float]:
    assert all(p.entrou for p in est.grupo), "alguma tarefa do grupo não passou"
    return [p.entrou[0] for p in est.grupo]


def _confere_sem_esperar(est: _Cenario, rotulo: str | None) -> None:
    passagem = _ultima(est)
    if rotulo is not None:
        assert passagem.rotulo == rotulo
    assert _tarefa(passagem).done(), "a tarefa ficou esperando"
    assert passagem.entrou, "a tarefa não passou"
    assert len(est.clock.slept) == passagem.slept_no_inicio, "a tarefa dormiu no relógio"


# ---------------------------------------------------------------------------------------------
# Dado


@given("o relógio controlado pelo teste")
def _dado_relogio(lim: _Cenario) -> None:
    assert lim.clock.monotonic() == 0.0


@given(parsers.re(r"um limitador configurado para guardar no máximo (?P<n>\d+) hosts"))
def _dado_limitador_com_max_hosts(n: str, lim: _Cenario) -> None:
    lim.max_hosts = int(n)


@given(
    parsers.re(
        r'o provedor "(?P<provedor>[^"]*)" limitado a (?P<taxa>\d+) requisições por segundo, '
        r"com rajada de (?P<rajada>\d+) e (?P<simultaneas>\d+) simultâneas"
    )
)
def _dado_provedor_limitado(
    provedor: str, taxa: str, rajada: str, simultaneas: str, lim: _Cenario
) -> None:
    lim.provedores[provedor] = ProviderLimit(float(taxa), int(rajada), int(simultaneas))


@given(parsers.re(r'1 tarefa que ocupa o host "(?P<host>[^"]*)" e termina com erro'))
def _dado_ocupa_host_e_erra(host: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_termina_com_erro(lim, lambda: lim.limites().host(host), host))


@given(parsers.re(r'1 tarefa que ocupa a chave "(?P<chave>[^"]*)" e termina com erro'))
def _dado_ocupa_chave_e_erra(chave: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_termina_com_erro(lim, lambda: lim.limites().exclusive(chave), chave))


# ---------------------------------------------------------------------------------------------
# Quando


@when(parsers.re(r'(?P<n>\d+) tarefas pedem passagem para o host "(?P<host>[^"]*)" ao mesmo tempo'))
def _quando_simultaneas_no_host(n: str, host: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_simultaneas(lim, int(n), lambda: lim.limites().host(host), host))


@when(parsers.re(r'1 tarefa ocupa o host "(?P<host>[^"]*)"'))
def _quando_ocupa_host(host: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_ocupa(lim, lambda: lim.limites().host(host), host))


@when(parsers.re(r'outra tarefa pede passagem para o host "(?P<host>[^"]*)"'))
def _quando_outra_no_host(host: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_pede_e_cede(lim, lambda: lim.limites().host(host), host))


@when("1000 hosts distintos são usados e liberados, um depois do outro")
def _quando_muitos_hosts(lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_usa_um_por_um(TOTAL_DE_USOS, lambda i: lim.limites().host(f"host{i}.example")))


@when(
    parsers.re(
        r'(?P<n>\d+) tarefas pedem passagem para o provedor "(?P<provedor>[^"]*)" no mesmo instante'
    )
)
def _quando_provedor_no_mesmo_instante(
    n: str, provedor: str, lim: _Cenario, run: Callable[..., Any]
) -> None:
    run(_simultaneas(lim, int(n), lambda: lim.limites().provider(provedor), f"provedor:{provedor}"))


@when(
    parsers.re(
        r'(?P<n>\d+) tarefas pedem passagem para o provedor "(?P<provedor>[^"]*)" '
        r"e ficam dentro do limite"
    )
)
def _quando_provedor_ficam_dentro(
    n: str, provedor: str, lim: _Cenario, run: Callable[..., Any]
) -> None:
    run(
        _ficam_dentro(
            lim,
            int(n),
            lambda: lim.limites().provider(provedor),
            f"provedor:{provedor}",
            lim.limite_de(provedor).max_concurrency,
        )
    )


@when(parsers.re(r'o provedor "(?P<provedor>[^"]*)" é adiado por (?P<segundos>\d+) segundos'))
def _quando_provedor_adiado(provedor: str, segundos: str, lim: _Cenario) -> None:
    lim.limites().defer_provider(provedor, float(segundos))


@when(parsers.re(r'1 tarefa pede passagem para o provedor "(?P<provedor>[^"]*)"'))
def _quando_uma_no_provedor(provedor: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_uma(lim, lambda: lim.limites().provider(provedor), f"provedor:{provedor}"))


@when(
    parsers.re(
        r'(?P<n>\d+) tarefas pedem exclusividade para a chave "(?P<chave>[^"]*)" ao mesmo tempo'
    )
)
def _quando_exclusivas_simultaneas(
    n: str, chave: str, lim: _Cenario, run: Callable[..., Any]
) -> None:
    run(_simultaneas(lim, int(n), lambda: lim.limites().exclusive(chave), chave))


@when(parsers.re(r'1 tarefa ocupa a chave "(?P<chave>[^"]*)"'))
def _quando_ocupa_chave(chave: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_ocupa(lim, lambda: lim.limites().exclusive(chave), chave))


@when(parsers.re(r'outra tarefa pede exclusividade para a chave "(?P<chave>[^"]*)"'))
def _quando_outra_na_chave(chave: str, lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_pede_e_cede(lim, lambda: lim.limites().exclusive(chave), chave))


@when("1000 chaves exclusivas distintas são usadas e liberadas, uma depois da outra")
def _quando_muitas_chaves(lim: _Cenario, run: Callable[..., Any]) -> None:
    run(_usa_um_por_um(TOTAL_DE_USOS, lambda i: lim.limites().exclusive(f"chave{i}")))


# ---------------------------------------------------------------------------------------------
# Então


@then("a tarefa passa sem esperar")
def _entao_passa_sem_esperar(lim: _Cenario) -> None:
    _confere_sem_esperar(lim, None)


@then(parsers.re(r'a tarefa de "(?P<rotulo>[^"]*)" passa sem esperar'))
def _entao_tarefa_de_passa_sem_esperar(rotulo: str, lim: _Cenario) -> None:
    _confere_sem_esperar(lim, rotulo)


@then("a segunda tarefa espera a primeira sair")
def _entao_segunda_espera_primeira(lim: _Cenario, run: Callable[..., Any]) -> None:
    segunda = _ultima(lim)
    primeira = lim.ocupante
    assert primeira is not None, "nenhuma tarefa ocupa o host"
    assert primeira.soltar is not None
    assert not segunda.entrou, "a segunda tarefa entrou antes da primeira sair"
    assert not _tarefa(segunda).done(), "a segunda tarefa terminou sem esperar"
    primeira.soltar.set()
    run(_espera_ate(lambda: bool(segunda.entrou)))
    assert primeira.saiu, "a primeira tarefa não saiu antes da segunda entrar"


@then(
    parsers.re(
        r'no máximo (?P<n>\d+) tarefas? esteve dentro do limite do host "(?P<host>[^"]*)" por vez'
    )
)
def _entao_max_no_host(n: str, host: str, lim: _Cenario) -> None:
    assert lim.max_dentro.get(host, 0) <= int(n)


@then(
    parsers.re(r'no máximo (?P<n>\d+) tarefas? esteve dentro da chave "(?P<chave>[^"]*)" por vez')
)
def _entao_max_na_chave(n: str, chave: str, lim: _Cenario) -> None:
    assert lim.max_dentro.get(chave, 0) <= int(n)


@then(parsers.re(r"no máximo (?P<n>\d+) tarefas estiveram dentro do limite ao mesmo tempo"))
def _entao_max_no_provedor(n: str, lim: _Cenario) -> None:
    maximo = max((v for k, v in lim.max_dentro.items() if k.startswith("provedor:")), default=0)
    assert maximo <= int(n)


@then(parsers.re(r"as (?P<n>\d+) tarefas passaram, uma depois da outra"))
def _entao_passaram_uma_depois_da_outra(n: str, lim: _Cenario) -> None:
    assert len(lim.grupo) == int(n)
    for passagem in lim.grupo:
        assert _tarefa(passagem).done()
        assert _tarefa(passagem).exception() is None
        assert passagem.entrou, "uma tarefa do grupo não passou"


@then(parsers.re(r"(?P<n>\d+) pass(?:am|a) imediatamente"))
def _entao_imediatas(n: str, lim: _Cenario) -> None:
    imediatas = [t for t in _entradas_do_grupo(lim) if t == 0]
    assert len(imediatas) == int(n)


@then(
    parsers.re(
        r"as outras (?P<n>\d+) passam ao longo dos (?P<segundos>\d+) segundos seguintes do relógio"
    )
)
def _entao_demais_ao_longo(n: str, segundos: str, lim: _Cenario) -> None:
    demais = sorted(t for t in _entradas_do_grupo(lim) if t > 0)
    assert len(demais) == int(n)
    assert all(t <= int(segundos) for t in demais)
    assert all(a < b for a, b in itertools.pairwise(demais))


@then(parsers.re(r"as outras (?P<n>\d+) passam uma por segundo do relógio"))
def _entao_demais_uma_por_segundo(n: str, lim: _Cenario) -> None:
    demais = sorted(t for t in _entradas_do_grupo(lim) if t > 0)
    assert demais == [float(i) for i in range(1, int(n) + 1)]


@then("nenhuma espera usou tempo real")
def _entao_sem_tempo_real(lim: _Cenario) -> None:
    assert time.perf_counter() - lim.inicio_real < LIMITE_TEMPO_REAL_SEGUNDOS


@then(parsers.re(r"a tarefa só passa depois de (?P<segundos>\d+) segundos do relógio"))
def _entao_so_passa_depois(segundos: str, lim: _Cenario) -> None:
    assert _primeira_entrada(_ultima(lim)) >= int(segundos)


@then("a tarefa passa depois de no máximo RETRY_AFTER_MAX_SECONDS segundos do relógio")
def _entao_passa_no_max_retry_after(lim: _Cenario) -> None:
    passagem = _ultima(lim)
    assert _primeira_entrada(passagem) <= RETRY_AFTER_MAX_SECONDS


@then(parsers.re(r"o limitador guarda no máximo (?P<n>\d+) hosts"))
def _entao_guarda_hosts(n: str, lim: _Cenario) -> None:
    assert len(lim.limites()._hosts) <= int(n)


@then("o limitador não guarda nenhuma chave exclusiva")
def _entao_sem_chave_exclusiva(lim: _Cenario) -> None:
    assert len(lim.limites()._exclusive) == 0
