"""Testes com banco do handler gratuito da T6 (spec 06, §5.4 e §6 R10; plano T6-12).

Funções síncronas: `run` executa os aguardáveis no laço único dos testes. Nenhuma chamada de rede:
o DNS é o dublê `FakeDnsResolver` (`fakes.dns`).
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

from app.core.clock import FrozenClock
from app.domain.deps import Deps
from app.domain.enums import MxStatus
from app.repositories.domains import (
    get_domain_by_fqdn,
    get_or_create_domain,
    set_catch_all,
    set_dns_result,
)
from app.services.email_validation.free_checks import resolve_domain_mx
from tests.conftest import Fakes
from tests.fixtures.t6.limits import LockingRateLimits

DOMINIO = "exemplo.example"


async def _semeia(
    deps: Deps,
    fqdn: str,
    *,
    status: MxStatus,
    checked_at: datetime,
    catch_all: bool | None = None,
) -> None:
    """Cria a linha do domínio com um estado de MX já gravado (outra execução, passado)."""
    async with deps.session_factory() as session, session.begin():
        row = await get_or_create_domain(session, fqdn)
        await set_dns_result(session, row.id, mx_status=status, now=checked_at)
        if catch_all is not None:
            await set_catch_all(session, row.id, catch_all)


async def _linha(deps: Deps, fqdn: str) -> tuple[Any, ...] | None:
    """(id, mx_status, checked_at, catch_all) da linha de `domains`, ou None."""
    async with deps.session_factory() as session:
        row = await get_domain_by_fqdn(session, fqdn)
        if row is None:
            return None
        return (row.id, row.mx_status, row.checked_at, row.catch_all)


def _exclusivos(fakes: Fakes) -> list[tuple[str, str]]:
    return [evento for evento in fakes.rate_limits.events if evento[0] == "exclusive"]


class _GravaNaEntrada(LockingRateLimits):
    """Dublê de exclusão que, ao entrar no bloco, roda `antes` (outra execução gravando MX)."""

    def __init__(self, antes: Callable[[], Awaitable[None]]) -> None:
        super().__init__()
        self._antes = antes

    @asynccontextmanager
    async def _entrada(self, key: str) -> AsyncIterator[None]:
        await self._antes()
        async with LockingRateLimits.exclusive(self, key):
            yield

    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
        return self._entrada(key)


def test_dominio_novo_consulta_uma_vez_e_grava_o_estado(
    run: Callable[[Awaitable[Any]], Any],
    deps: Deps,
    fakes: Fakes,
    clock: FrozenClock,
) -> None:
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    status = run(resolve_domain_mx(deps, DOMINIO, {}))

    assert status == MxStatus.HAS_MX
    assert fakes.dns.mx_calls == [DOMINIO]
    id_, mx_status, checked_at, catch_all = run(_linha(deps, DOMINIO))
    assert ("exclusive", f"dns:{id_}") in fakes.rate_limits.events
    assert mx_status == MxStatus.HAS_MX
    assert checked_at == clock.now()
    assert catch_all is None


def test_mesmo_memo_nao_consulta_de_novo(
    run: Callable[[Awaitable[Any]], Any], deps: Deps, fakes: Fakes
) -> None:
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)
    memo: dict[str, MxStatus] = {}
    run(resolve_domain_mx(deps, DOMINIO, memo))

    status = run(resolve_domain_mx(deps, DOMINIO, memo))

    assert status == MxStatus.HAS_MX
    assert fakes.dns.mx_calls == [DOMINIO]


def test_memo_novo_usa_o_estado_do_banco_sem_evento_exclusive(
    run: Callable[[Awaitable[Any]], Any], deps: Deps, fakes: Fakes
) -> None:
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)
    run(resolve_domain_mx(deps, DOMINIO, {}))
    exclusivos_antes = len(_exclusivos(fakes))

    status = run(resolve_domain_mx(deps, DOMINIO, {}))

    assert status == MxStatus.HAS_MX
    assert fakes.dns.mx_calls == [DOMINIO]
    assert len(_exclusivos(fakes)) == exclusivos_antes


def test_estado_vencido_consulta_de_novo_e_zera_catch_all(
    run: Callable[[Awaitable[Any]], Any],
    deps: Deps,
    fakes: Fakes,
    clock: FrozenClock,
) -> None:
    ha_91_dias = clock.now() - timedelta(days=91)
    run(_semeia(deps, DOMINIO, status=MxStatus.HAS_MX, checked_at=ha_91_dias, catch_all=True))
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    status = run(resolve_domain_mx(deps, DOMINIO, {}))

    assert status == MxStatus.HAS_MX
    assert fakes.dns.mx_calls == [DOMINIO]
    _, mx_status, checked_at, catch_all = run(_linha(deps, DOMINIO))
    assert mx_status == MxStatus.HAS_MX
    assert checked_at == clock.now()
    assert catch_all is None


def test_temporary_error_nao_muda_a_linha_e_entra_no_memo(
    run: Callable[[Awaitable[Any]], Any],
    deps: Deps,
    fakes: Fakes,
    clock: FrozenClock,
) -> None:
    ha_91_dias = clock.now() - timedelta(days=91)
    run(_semeia(deps, DOMINIO, status=MxStatus.HAS_MX, checked_at=ha_91_dias))
    fakes.dns.set_mx_status(DOMINIO, MxStatus.TEMPORARY_ERROR)
    memo: dict[str, MxStatus] = {}

    status = run(resolve_domain_mx(deps, DOMINIO, memo))

    assert status == MxStatus.TEMPORARY_ERROR
    _, mx_status, checked_at, _ = run(_linha(deps, DOMINIO))
    assert mx_status == MxStatus.HAS_MX
    assert checked_at == ha_91_dias

    segunda = run(resolve_domain_mx(deps, DOMINIO, memo))

    assert segunda == MxStatus.TEMPORARY_ERROR
    assert fakes.dns.mx_calls == [DOMINIO]


def test_estado_relido_dentro_do_exclusive_nao_consulta(
    run: Callable[[Awaitable[Any]], Any],
    deps: Deps,
    fakes: Fakes,
    clock: FrozenClock,
) -> None:
    async def outra_execucao_grava() -> None:
        await _semeia(deps, DOMINIO, status=MxStatus.HAS_MX, checked_at=clock.now())

    # a linha existe como NOT_CHECKED na primeira leitura; a outra execução grava ao entrar
    run(_semeia(deps, DOMINIO, status=MxStatus.NOT_CHECKED, checked_at=clock.now()))
    limites = _GravaNaEntrada(outra_execucao_grava)
    deps_com_gancho = dataclasses.replace(deps, rate_limits=limites)
    fakes.dns.set_mx_status(DOMINIO, MxStatus.NO_MX)

    status = run(resolve_domain_mx(deps_com_gancho, DOMINIO, {}))

    assert status == MxStatus.HAS_MX
    assert fakes.dns.mx_calls == []


def test_localhost_devolve_no_mx_sem_consulta_nem_linha(
    run: Callable[[Awaitable[Any]], Any], deps: Deps, fakes: Fakes
) -> None:
    status = run(resolve_domain_mx(deps, "localhost", {}))

    assert status == MxStatus.NO_MX
    assert fakes.dns.mx_calls == []
    assert _exclusivos(fakes) == []
    assert run(_linha(deps, "localhost")) is None


def test_log_mx_lookup_uma_linha_por_consulta(
    run: Callable[[Awaitable[Any]], Any],
    deps: Deps,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)
    memo: dict[str, MxStatus] = {}

    run(resolve_domain_mx(deps, DOMINIO, memo))
    run(resolve_domain_mx(deps, DOMINIO, memo))

    registros = [
        json.loads(linha) for linha in log_lines if json.loads(linha)["event"] == "t6.mx.lookup"
    ]
    assert len(registros) == 1
    assert registros[0]["domain"] == DOMINIO
    assert registros[0]["mx_status"] == MxStatus.HAS_MX.value
