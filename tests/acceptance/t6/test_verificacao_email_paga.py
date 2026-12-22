"""Verificação paga de e-mail (spec 06, §7.3; R11, R13 a R17; decisões P4, P5, P11, P12).

Ativa os 21 cenários de `verificacao_email_paga.feature` sem a tag `@R18`, ligados por nome (P1).
Os cenários `@R18` ficam em `test_adaptador_millionverifier.py` (T6-16).

Steps de uso exclusivo deste arquivo. O step de tarifa do Background e os de empresa, contato,
job, supressão, etapa e log estão no `conftest.py` da T6. O passo que depende de
ferramenta ainda não entregue (T6-21) levanta `NotImplementedError` de propósito.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from pytest_bdd import given, parsers, scenario, then, when

from app.core.clock import FrozenClock
from app.core.errors import (
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.core.hashing import value_hash
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    MxStatus,
    Step,
    SuppressionReason,
)
from app.domain.models import JobOptions, StepContext
from app.repositories import domains as domains_repo
from app.repositories.models import SuppressionRow
from app.repositories.types import ContactCheckUpsert, ContactUpsert
from app.services.email_validation.paid_handler import ValidatePaidHandler
from tests.acceptance.t6._etapa import (
    empresa_da_vez,
    gravar_contato,
    gravar_verificacao,
    ler_verificacao,
)
from tests.conftest import Fakes
from tests.fixtures.t6.limits import LockingRateLimits
from tests.fixtures.t6.verifier import ScriptedEmailVerifier

_FEATURE = "t6/verificacao_email_paga.feature"

# Falhas do verificador (R17) e o código de R18 que cada uma gera.
_ERROS_DE_FALHA: dict[str, Callable[[], Exception]] = {
    "tempo esgotado": lambda: ProviderTimeoutError(
        "tempo esgotado", error_code="EMAIL_VERIFIER_TIMEOUT"
    ),
    "limite de requisições (429)": lambda: ProviderRateLimitedError(
        "limite de requisições (429)", error_code="EMAIL_VERIFIER_RATE_LIMIT"
    ),
    "erro do servidor (503)": lambda: ProviderTemporaryError(
        "erro do servidor (503)", error_code="EMAIL_VERIFIER_UNAVAILABLE"
    ),
}


def _verificador(fakes: Fakes) -> ScriptedEmailVerifier:
    """O verificador roteirizado da T6 (o `conftest.py` troca `fakes.email_verifier`)."""
    assert isinstance(fakes.email_verifier, ScriptedEmailVerifier)
    return fakes.email_verifier


def _aprova_na_fase_gratuita(
    valor: str,
    origem: ContactOrigin,
    ctx: Any,
    deps: Deps,
    session: Any,
    run: Callable[..., Any],
) -> None:
    """Contato com verificação `NOT_CHECKED` da fase gratuita (fresca, provider local)."""
    gravar_contato(
        deps,
        session,
        run,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=origem,
            company_id=empresa_da_vez(ctx),
        ),
    )
    agora = deps.clock.now()
    gravar_verificacao(
        deps,
        session,
        run,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            status=EmailCheckStatus.NOT_CHECKED,
            provider="local",
            expires_at=agora + timedelta(days=deps.settings.email_check_ttl_days),
            metadata_minimized={"stage": "free_passed"},
        ),
        now=agora,
    )


def _marca_catch_all(
    fqdn: str, quando: Any, deps: Deps, session: Any, run: Callable[..., Any]
) -> None:
    """Domínio com MX aproveitável e catch-all marcado, como a fase gratuita deixaria (D6-2)."""
    dominio = run(domains_repo.get_or_create_domain(session, fqdn))
    run(domains_repo.set_dns_result(session, dominio.id, mx_status=MxStatus.HAS_MX, now=quando))
    run(domains_repo.set_catch_all(session, dominio.id, True))


# --- Dado: aprovação na fase gratuita -----------------------------------------------------------


@given(parsers.re(r'o e-mail "(?P<valor>[^"]*)" da empresa aprovado na fase gratuita'))
def _email_aprovado_na_fase_gratuita(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    _aprova_na_fase_gratuita(valor, ContactOrigin.IMPORT, ctx, deps, db_session, run)


@given(
    parsers.re(
        r'o e-mail "(?P<valor>[^"]*)" da empresa, vindo do cadastro da Receita,'
        r" aprovado na fase gratuita"
    )
)
def _email_da_receita_aprovado_na_fase_gratuita(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    _aprova_na_fase_gratuita(valor, ContactOrigin.REGISTRY, ctx, deps, db_session, run)


@given(parsers.re(r"os e-mails (?P<lista>.+) da empresa aprovados na fase gratuita"))
def _emails_aprovados_na_fase_gratuita(
    lista: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    for valor in re.findall(r'"([^"]*)"', lista):
        _aprova_na_fase_gratuita(valor, ContactOrigin.IMPORT, ctx, deps, db_session, run)


# --- Dado: comportamento do verificador ---------------------------------------------------------


@given(
    parsers.re(
        r"o verificador responde (?P<estado>[A-Z_]+)"
        r'(?: (?P<cobranca>cobrável|não cobrável))? para "(?P<valor>[^"]*)"'
    )
)
def _verificador_responde(estado: str, cobranca: str | None, valor: str, fakes: Fakes) -> None:
    _verificador(fakes).respond(
        valor, EmailCheckStatus[estado], units=0 if cobranca == "não cobrável" else 1
    )


@given(
    parsers.re(
        r"o verificador responde (?P<estado>[A-Z_]+)"
        r'(?: (?P<cobranca>cobrável|não cobrável))? para qualquer endereço de "(?P<dominio>[^"]*)"'
    )
)
def _verificador_responde_dominio(
    estado: str, cobranca: str | None, dominio: str, fakes: Fakes
) -> None:
    _verificador(fakes).respond(
        None,
        EmailCheckStatus[estado],
        units=0 if cobranca == "não cobrável" else 1,
        domain=dominio,
    )


@given(
    parsers.re(
        r"o verificador responde (?P<estado>[A-Z_]+)"
        r"(?: (?P<cobranca>cobrável|não cobrável))? para qualquer endereço"
    )
)
def _verificador_responde_qualquer(estado: str, cobranca: str | None, fakes: Fakes) -> None:
    _verificador(fakes).respond(
        None, EmailCheckStatus[estado], units=0 if cobranca == "não cobrável" else 1
    )


@given(
    parsers.re(
        r"o verificador falha com (?P<falha>tempo esgotado|limite de requisições \(429\)"
        r'|erro do servidor \(503\)) para "(?P<valor>[^"]*)"'
    )
)
def _verificador_falha(falha: str, valor: str, fakes: Fakes) -> None:
    _verificador(fakes).fail(valor, _ERROS_DE_FALHA[falha]())


@given(
    parsers.re(
        r"o verificador falha com limite de requisições e Retry-After de (?P<segundos>\d+)"
        r" segundos"
    )
)
def _verificador_falha_com_retry_after(segundos: str, fakes: Fakes) -> None:
    _verificador(fakes).fail(
        None,
        ProviderRateLimitedError(
            "limite de requisições (429)",
            error_code="EMAIL_VERIFIER_RATE_LIMIT",
            retry_after_seconds=float(segundos),
        ),
    )


@given(parsers.re(r"o verificador recusa a chamada de forma definitiva"))
def _verificador_recusa(fakes: Fakes) -> None:
    _verificador(fakes).fail(
        None,
        ProviderPermanentError("recusa definitiva", error_code="EMAIL_VERIFIER_REJECTED"),
    )


# --- Dado: verificações, domínios e supressão ---------------------------------------------------


@given(parsers.re(r'a verificação TEMPORARY_ERROR do provedor para o e-mail "(?P<valor>[^"]*)"'))
def _verificacao_temporary_error(
    valor: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    agora = deps.clock.now()
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            status=EmailCheckStatus.TEMPORARY_ERROR,
            provider="fake",
            expires_at=agora,
            metadata_minimized={"stage": "provider", "reason": "EMAIL_VERIFIER_TIMEOUT"},
        ),
        now=agora,
    )


@given(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" marcado como catch-all'))
def _dominio_marcado_catch_all(
    fqdn: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    _marca_catch_all(fqdn, deps.clock.now(), deps, db_session, run)


@given(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" marcado como catch-all há (?P<dias>\d+) dias'))
def _dominio_marcado_catch_all_ha_dias(
    fqdn: str, dias: str, clock: FrozenClock, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    _marca_catch_all(fqdn, clock.now() - timedelta(days=int(dias)), deps, db_session, run)


@given(parsers.re(r"DOMAIN_TTL_DAYS é (?P<n>\d+)"))
def _domain_ttl_dias(n: str, deps: Deps) -> None:
    assert deps.settings.domain_ttl_days == int(n)


@given(
    parsers.re(
        r'o e-mail "(?P<valor>[^"]*)" entra na lista de supressão durante a chamada ao verificador'
    )
)
def _email_entra_na_supressao_durante_a_chamada(
    valor: str, deps: Deps, fakes: Fakes, clock: FrozenClock
) -> None:
    """P5/D2: só a linha de `suppression_list`; `add_suppression` apagaria a verificação."""

    async def _suprime(email: str) -> None:
        if email != valor:
            return
        async with deps.session_factory() as session, session.begin():
            session.add(
                SuppressionRow(
                    type=ContactType.EMAIL,
                    value_hash=value_hash(valor, deps.settings.pepper),
                    reason=SuppressionReason.OPPOSITION,
                    created_at=clock.now(),
                )
            )
        fakes.suppression.suppress(ContactType.EMAIL, valor)

    _verificador(fakes).on_verify = _suprime


# --- Quando -------------------------------------------------------------------------------------


@when(parsers.re(r"a etapa VALIDATE_PAID roda ao mesmo tempo para as duas empresas"))
def _quando_roda_ao_mesmo_tempo(
    ctx: Any,
    deps: Deps,
    db_session: Any,
    db_connection: Any,
    committed_session_factory: Any,
    run: Callable[..., Any],
) -> None:
    """R11: dois `handle` em `asyncio.gather`, sessões com commit real e exclusão por valor."""
    # Os dados dos `Dado` precisam ficar visíveis às outras conexões.
    run(db_session.commit())
    run(db_connection.commit())
    deps2 = dataclasses.replace(
        deps, session_factory=committed_session_factory, rate_limits=LockingRateLimits()
    )
    handler = ValidatePaidHandler(deps2)
    contextos = [
        StepContext(
            job_id=ctx.job_id,
            job_item_id=uuid4(),
            company_id=company_id,
            step=Step.VALIDATE_PAID,
            options=JobOptions(email_verification_enabled=True),
            attempt=1,
        )
        for company_id in ctx.companies.values()
    ]
    assert len(contextos) == 2, "preparação inválida: o cenário exige duas empresas"

    async def _ao_mesmo_tempo() -> None:
        await asyncio.gather(*(handler.handle(c) for c in contextos))

    run(_ao_mesmo_tempo())
    db_session.expire_all()


# --- Então: verificador e custo -----------------------------------------------------------------


@then(parsers.re(r"o verificador foi chamado (?P<n>\d+) vez(?:es)?"))
def _entao_verificador_chamado(n: str, fakes: Fakes) -> None:
    assert len(_verificador(fakes).calls) == int(n)


@then(parsers.re(r"o verificador não foi chamado"))
def _entao_verificador_nao_chamado(fakes: Fakes) -> None:
    assert _verificador(fakes).calls == []


@then(
    parsers.re(r'o custo de "(?P<x>[^"]*)" foi reservado antes da chamada e liquidado depois dela')
)
def _entao_custo_reservado_e_liquidado(x: str, fakes: Fakes) -> None:
    primeira = _verificador(fakes).charges_seen[0]
    assert primeira is not None, "nenhuma reserva estava aberta no instante da chamada"
    assert primeira.estimated_cost_usd == Decimal(x)
    assert fakes.budget.spent_usd == Decimal(x)


@then(
    parsers.re(
        r"o uso do provedor registra (?P<n>\d+) unidades? (?:cobradas )?"
        r'com custo real "(?P<x>[^"]*)"'
    )
)
def _entao_uso_registrado(n: str, x: str, fakes: Fakes) -> None:
    assert fakes.budget.charges, "nenhuma reserva foi feita"
    ultima = fakes.budget.charges[-1]
    assert ultima.actual_units == int(n)
    assert ultima.actual_cost_usd == Decimal(x)


@then(parsers.re(r"nenhuma reserva fica aberta"))
def _entao_nenhuma_reserva_aberta(fakes: Fakes) -> None:
    assert all(charge.settled for charge in fakes.budget.charges)


@then(parsers.re(r'o valor gasto no orçamento é "(?P<x>[^"]*)"'))
def _entao_valor_gasto(x: str, fakes: Fakes) -> None:
    assert fakes.budget.spent_usd == Decimal(x)


@then(parsers.re(r"as chamadas ao provedor do verificador ficam adiadas por (?P<n>\d+) segundos"))
def _entao_chamadas_adiadas(n: str, fakes: Fakes) -> None:
    assert fakes.rate_limits.deferred == [("fake", float(n))]


# --- Então: verificações e domínio --------------------------------------------------------------


@then(
    parsers.re(r"a verificação registra o provedor e a data, e expira em EMAIL_CHECK_TTL_DAYS dias")
)
def _entao_verificacao_registra_provedor_e_data(ctx: Any, deps: Deps, clock: FrozenClock) -> None:
    linha = ctx.extra["check"]
    assert linha.provider == "fake"
    assert linha.checked_at == clock.now()
    assert linha.expires_at == clock.now() + timedelta(days=deps.settings.email_check_ttl_days)


@then(parsers.re(r"as verificações dos e-mails (?P<lista>.+) ficam (?P<estado>[A-Z_]+)"))
def _entao_verificacoes_dos_emails_ficam(
    lista: str, estado: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    for valor in re.findall(r'"([^"]*)"', lista):
        linha = ler_verificacao(deps, db_session, run, ContactType.EMAIL, valor)
        assert linha is not None, "não há verificação gravada para o contato"
        assert linha.status == estado, f"estado gravado: {linha.status}, esperado: {estado}"


@then(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" fica marcado como catch-all'))
def _entao_dominio_fica_catch_all(fqdn: str, db_session: Any, run: Callable[..., Any]) -> None:
    db_session.expire_all()
    dominio = run(domains_repo.get_domain_by_fqdn(db_session, fqdn))
    assert dominio is not None, "domínio não encontrado"
    assert dominio.catch_all is True


# --- Então: nova tentativa ----------------------------------------------------------------------


@then(parsers.re(r"a etapa pede nova tentativa em pelo menos (?P<n>\d+) segundos"))
def _entao_nova_tentativa_em_segundos(n: str, ctx: Any) -> None:
    assert ctx.error is not None, "a etapa não falhou"
    assert ctx.error.retryable, "o erro não pede nova tentativa"
    assert ctx.error.retry_after_seconds is not None
    assert ctx.error.retry_after_seconds >= int(n)


# --- Cenários -----------------------------------------------------------------------------------


@scenario(_FEATURE, "e-mail aprovado na fase gratuita é verificado uma vez")
def test_email_aprovado_na_fase_gratuita_e_verificado_uma_vez() -> None:
    """R13, R15, R16: uma verificação, custo reservado antes e liquidado depois."""


@scenario(_FEATURE, "quem não passou pela fase gratuita não é enviado ao provedor")
def test_quem_nao_passou_pela_fase_gratuita_nao_e_enviado() -> None:
    """R13: esquema com dois exemplos (SYNTAX_INVALID, DOMAIN_INVALID)."""


@scenario(_FEATURE, "contato sem verificação gratuita registrada não é enviado ao provedor")
def test_contato_sem_verificacao_gratuita_nao_e_enviado() -> None:
    """R13."""


@scenario(_FEATURE, "job sem verificação de e-mail habilitada não gasta")
def test_job_sem_verificacao_de_email_habilitada_nao_gasta() -> None:
    """R13."""


@scenario(_FEATURE, "resultado dentro da validade não é pago de novo")
def test_resultado_dentro_da_validade_nao_e_pago_de_novo() -> None:
    """R11: esquema com quatro exemplos (um por estado)."""


@scenario(_FEATURE, "o mesmo valor em duas empresas processadas ao mesmo tempo é pago uma vez")
def test_o_mesmo_valor_em_duas_empresas_ao_mesmo_tempo_e_pago_uma_vez() -> None:
    """R11. Passa pelo step `T6-22`."""


@scenario(
    _FEATURE, "e-mail do cadastro da Receita aprovado na fase gratuita é verificado e pago uma vez"
)
def test_email_do_cadastro_da_receita_aprovado_e_pago_uma_vez() -> None:
    """R11, R13 (ADR-0005)."""


@scenario(_FEATURE, "valor vindo da Receita que outra empresa já verificou não é pago de novo")
def test_valor_vindo_da_receita_que_outra_empresa_ja_verificou_nao_e_pago() -> None:
    """R11 (ADR-0005)."""


@scenario(_FEATURE, "valor suprimido depois da fase gratuita não é enviado ao provedor")
def test_valor_suprimido_depois_da_fase_gratuita_nao_e_enviado() -> None:
    """R12."""


@scenario(_FEATURE, "catch-all marca o domínio e nunca vira entregável")
def test_catch_all_marca_o_dominio_e_nunca_vira_entregavel() -> None:
    """R14, R16."""


@scenario(_FEATURE, "domínio já conhecido como catch-all não consome novas verificações")
def test_dominio_ja_conhecido_como_catch_all_nao_consome_verificacoes() -> None:
    """R14."""


@scenario(_FEATURE, "no mesmo lote, o primeiro catch-all poupa os demais endereços do domínio")
def test_no_mesmo_lote_o_primeiro_catch_all_poupa_os_demais() -> None:
    """R14."""


@scenario(_FEATURE, "marca de catch-all com verificação de domínio vencida não é usada como atalho")
def test_marca_de_catch_all_vencida_nao_e_usada_como_atalho() -> None:
    """R14, R10 (D6-2)."""


@scenario(
    _FEATURE,
    "valor suprimido entre a chamada paga e a gravação não é gravado nem contado como verificado",
)
def test_valor_suprimido_entre_a_chamada_e_a_gravacao_nao_e_gravado() -> None:
    """R16, R12 (D6-1). Passa pelo step `T6-21`."""


@scenario(_FEATURE, "resultado do provedor vira estado do contato")
def test_resultado_do_provedor_vira_estado_do_contato() -> None:
    """R16: esquema com quatro exemplos."""


@scenario(_FEATURE, "sem saldo, nenhuma chamada paga acontece e o que já foi feito fica salvo")
def test_sem_saldo_nenhuma_chamada_paga_acontece() -> None:
    """R15."""


@scenario(_FEATURE, "resultado não cobrado devolve a reserva")
def test_resultado_nao_cobrado_devolve_a_reserva() -> None:
    """R15."""


@scenario(_FEATURE, "falha temporária do provedor libera a reserva e pede nova tentativa")
def test_falha_temporaria_do_provedor_libera_a_reserva() -> None:
    """R17: esquema com três exemplos (timeout, 429, 503)."""


@scenario(_FEATURE, "limite de requisições repassa o Retry-After")
def test_limite_de_requisicoes_repassa_o_retry_after() -> None:
    """R17."""


@scenario(_FEATURE, "nova tentativa retoma o valor que ficou em erro temporário")
def test_nova_tentativa_retoma_o_valor_em_erro_temporario() -> None:
    """R17."""


@scenario(_FEATURE, "recusa definitiva do provedor não é repetida")
def test_recusa_definitiva_do_provedor_nao_e_repetida() -> None:
    """R17."""
