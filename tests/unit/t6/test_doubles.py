"""Dublês de teste da T6 (spec 06, §9).

Verificador roteirizado, limites com exclusão e tarifa de teste.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.clock import FrozenClock
from app.core.errors import ProviderTimeoutError
from app.core.tariffs import load_tariffs
from app.domain.enums import EmailCheckStatus, Step
from app.providers.fakes import FakeBudgetGate
from app.services.email_validation.free_handler import ValidateFreeHandler
from app.services.email_validation.paid_handler import ValidatePaidHandler
from tests.fixtures.t6.limits import LockingRateLimits
from tests.fixtures.t6.verifier import ScriptedEmailVerifier

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
TARIFAS = Path("tests/fixtures/t6/tariffs_t6.toml")
DELIVERABLE = EmailCheckStatus.DELIVERABLE
CATCH_ALL = EmailCheckStatus.CATCH_ALL
UNDELIVERABLE = EmailCheckStatus.UNDELIVERABLE
UNKNOWN = EmailCheckStatus.UNKNOWN


def _gate() -> FakeBudgetGate:
    return FakeBudgetGate(load_tariffs(TARIFAS), FrozenClock(NOW))


async def test_resposta_cobravel_informa_uma_unidade_ao_bloco_de_cobranca() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond("a@x.example", DELIVERABLE)
    gate = _gate()

    async with gate.charge(job_id=None, provider="fake", operation="verify") as cobranca:
        resultado = await verificador.verify("a@x.example")

    assert resultado.status is DELIVERABLE
    assert resultado.provider == "fake"
    assert cobranca.actual_units == 1
    assert verificador.charges_seen == [cobranca]


async def test_resposta_com_units_zero_nao_cobra() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond("a@x.example", UNDELIVERABLE, units=0)
    gate = _gate()

    async with gate.charge(job_id=None, provider="fake", operation="verify") as cobranca:
        await verificador.verify("a@x.example")

    assert cobranca.actual_units == 0


async def test_resposta_com_units_none_nao_informa_uso() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond("a@x.example", DELIVERABLE, units=None)
    gate = _gate()

    async with gate.charge(job_id=None, provider="fake", operation="verify") as cobranca:
        await verificador.verify("a@x.example")
        assert cobranca.reported is False


async def test_roteiro_por_dominio_vale_para_qualquer_endereco_do_dominio() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond(None, CATCH_ALL, units=0, domain="pegatudo.example")

    primeiro = await verificador.verify("ana@pegatudo.example")
    segundo = await verificador.verify("bia@pegatudo.example")

    assert primeiro.status is CATCH_ALL
    assert segundo.status is CATCH_ALL


async def test_roteiro_geral_vale_para_todos_os_enderecos() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond(None, DELIVERABLE)

    resultado = await verificador.verify("ana@qualquer.example")

    assert resultado.status is DELIVERABLE


async def test_endereco_vence_dominio_que_vence_o_geral() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond(None, UNDELIVERABLE)
    verificador.respond(None, CATCH_ALL, domain="pegatudo.example")
    verificador.respond("ana@pegatudo.example", DELIVERABLE)

    assert (await verificador.verify("ana@pegatudo.example")).status is DELIVERABLE
    assert (await verificador.verify("bia@pegatudo.example")).status is CATCH_ALL
    assert (await verificador.verify("cai@outro.example")).status is UNDELIVERABLE


async def test_sem_roteiro_devolve_unknown() -> None:
    verificador = ScriptedEmailVerifier()

    resultado = await verificador.verify("ana@nada.example")

    assert resultado.status is UNKNOWN


async def test_falha_roteirizada_levanta_o_mesmo_objeto_e_registra_a_chamada() -> None:
    verificador = ScriptedEmailVerifier()
    erro = ProviderTimeoutError("t", error_code="EMAIL_VERIFIER_TIMEOUT")
    verificador.fail("a@x.example", erro)

    with pytest.raises(ProviderTimeoutError) as info:
        await verificador.verify("a@x.example")

    assert info.value is erro
    assert verificador.calls == ["a@x.example"]


async def test_on_verify_e_aguardado_antes_da_resposta() -> None:
    visitados: list[str] = []

    async def gancho(email: str) -> None:
        await asyncio.sleep(0)
        visitados.append(email)

    verificador = ScriptedEmailVerifier()
    verificador.on_verify = gancho
    verificador.respond("a@x.example", DELIVERABLE)

    resultado = await verificador.verify("a@x.example")

    assert visitados == ["a@x.example"]
    assert resultado.status is DELIVERABLE


async def test_charges_seen_registra_none_fora_de_cobranca() -> None:
    verificador = ScriptedEmailVerifier()
    verificador.respond(None, DELIVERABLE)

    await verificador.verify("a@x.example")

    assert verificador.charges_seen == [None]


async def test_exclusive_da_mesma_chave_nao_sobrepoe_os_blocos() -> None:
    limites = LockingRateLimits()
    dentro = 0
    maximo = 0

    async def corrotina() -> None:
        nonlocal dentro, maximo
        async with limites.exclusive("k"):
            dentro += 1
            maximo = max(maximo, dentro)
            await asyncio.sleep(0.01)
            dentro -= 1

    await asyncio.gather(corrotina(), corrotina())

    assert maximo == 1
    assert limites.max_concurrent[("exclusive", "k")] == 1


async def test_exclusive_de_chaves_diferentes_nao_se_bloqueia() -> None:
    limites = LockingRateLimits()

    async def aninhado() -> None:
        async with limites.exclusive("a"), limites.exclusive("b"):
            pass

    await asyncio.wait_for(aninhado(), timeout=1)


def test_defer_provider_fica_registrado() -> None:
    limites = LockingRateLimits()

    limites.defer_provider("fake", 30)

    assert limites.deferred == [("fake", 30)]


def test_tarifa_de_teste_custa_0_0039_por_unidade_de_verificacao() -> None:
    tarifas = load_tariffs(TARIFAS)

    assert tarifas.cost("fake", "verify", 1, date(2026, 12, 21)) == Decimal("0.0039")


def test_handler_gratuito_tem_etapa_validate_free() -> None:
    assert ValidateFreeHandler(object()).step is Step.VALIDATE_FREE


def test_handler_pago_tem_etapa_validate_paid() -> None:
    assert ValidatePaidHandler(object()).step is Step.VALIDATE_PAID
