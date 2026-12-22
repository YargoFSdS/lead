"""Testes com banco do handler gratuito da T6 (spec 06, §5.4 e §6 R10; plano T6-12).

Funções síncronas: `run` executa os aguardáveis no laço único dos testes. Nenhuma chamada de rede:
o DNS é o dublê `FakeDnsResolver` (`fakes.dns`).
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.clock import FrozenClock
from app.core.errors import RetryableError
from app.core.hashing import value_hash
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    MxStatus,
    PhoneCheckStatus,
    PhoneLineType,
    Step,
    StepOutcome,
    SuppressionReason,
)
from app.domain.models import JobOptions, StepContext
from app.domain.ports import StepHandler
from app.repositories.domains import (
    get_domain_by_fqdn,
    get_or_create_domain,
    set_catch_all,
    set_dns_result,
)
from app.repositories.models import SuppressionRow
from app.repositories.types import ContactCheckUpsert, ContactUpsert
from app.services.email_validation.free_checks import resolve_domain_mx
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t6._etapa import (
    cadastra_empresa,
    confirma_dominio,
    gravar_contato,
    gravar_verificacao,
    ler_verificacao,
    publica_contato_no_site,
    roda_etapa,
)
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


# --- ValidateFreeHandler: listagem, frescor, supressão e telefone (T6-13) ----------------------

FONE = "+5511999998888"
EMPRESA = "Acme"


def _empresa_com(
    ctx: ScenarioState,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    contatos: list[tuple[ContactType, str, ContactOrigin]],
) -> None:
    empresa = cadastra_empresa(ctx, EMPRESA, make_company, db_session, run, deps.clock.now())
    for tipo, valor, origem in contatos:
        gravar_contato(
            deps,
            db_session,
            run,
            ContactUpsert(type=tipo, normalized_value=valor, origin=origem, company_id=empresa),
        )


def _etapa(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
) -> Any:
    roda_etapa(Step.VALIDATE_FREE, EMPRESA, ctx, deps, handlers, db_session, run)
    assert ctx.error is None
    return ctx.result


def test_sem_contatos_pula_para_a_fase_paga(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(ctx, deps, db_session, run, make_company, [])

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert resultado.outcome == StepOutcome.SKIPPED
    assert resultado.next_step == Step.VALIDATE_PAID
    assert resultado.counters == {}


def test_verificacao_fresca_nao_e_reprocessada(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    clock: FrozenClock,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.PHONE, FONE, ContactOrigin.IMPORT)]
    )
    antes = clock.now() - timedelta(days=3)
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.PHONE,
            normalized_value=FONE,
            status=PhoneCheckStatus.FORMAT_VALID,
            provider="local",
            line_type=PhoneLineType.MOBILE,
            metadata_minimized={"stage": "format", "lib": "x"},
        ),
        antes,
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert resultado.outcome == StepOutcome.SKIPPED
    assert resultado.next_step == Step.VALIDATE_PAID
    assert fakes.dns.mx_calls == []
    linha = ler_verificacao(deps, db_session, run, ContactType.PHONE, FONE)
    assert linha is not None
    assert linha.checked_at == antes
    assert fakes.suppression.calls == []


def test_telefone_valido_grava_formato_sem_afirmar_linha_ativa(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.PHONE, FONE, ContactOrigin.IMPORT)]
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    linha = ler_verificacao(deps, db_session, run, ContactType.PHONE, FONE)
    assert linha is not None
    assert linha.status == PhoneCheckStatus.FORMAT_VALID
    assert linha.line_type == PhoneLineType.MOBILE
    assert linha.provider == "local"
    assert linha.expires_at is None
    assert set(linha.metadata_minimized) == {"stage", "lib"}
    assert resultado.counters == {"phone.status.format_valid": 1}
    assert resultado.outcome == StepOutcome.DONE
    assert resultado.next_step == Step.VALIDATE_PAID


def test_mesmo_telefone_de_duas_origens_vira_uma_linha(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [
            (ContactType.PHONE, FONE, ContactOrigin.IMPORT),
            (ContactType.PHONE, FONE, ContactOrigin.REGISTRY),
        ],
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert resultado.counters == {"phone.status.format_valid": 1}


def test_email_suprimido_nao_grava_e_conta(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    email = "contato@exemplo.example"
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.EMAIL, email, ContactOrigin.IMPORT)]
    )
    fakes.suppression.suppress(ContactType.EMAIL, email)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert ler_verificacao(deps, db_session, run, ContactType.EMAIL, email) is None
    assert resultado.counters == {"email.suppressed_skipped": 1}
    assert resultado.outcome == StepOutcome.SKIPPED
    assert (ContactType.EMAIL, email) in fakes.suppression.calls
    assert value_hash(email, deps.settings.pepper) not in [v for _, v in fakes.suppression.calls]
    assert fakes.dns.mx_calls == []


def test_telefone_suprimido_vai_so_para_o_log(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    log_lines: list[str],
) -> None:
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.PHONE, FONE, ContactOrigin.IMPORT)]
    )
    fakes.suppression.suppress(ContactType.PHONE, FONE)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert ler_verificacao(deps, db_session, run, ContactType.PHONE, FONE) is None
    assert resultado.counters == {}
    registros = [json.loads(linha) for linha in log_lines]
    finais = [r for r in registros if r["event"] == "t6.free.done"]
    assert len(finais) == 1
    assert finais[0]["phones_suppressed"] == 1


def test_supressao_so_no_banco_barra_a_gravacao(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.PHONE, FONE, ContactOrigin.IMPORT)]
    )
    db_session.add(
        SuppressionRow(
            type=ContactType.PHONE,
            value_hash=value_hash(FONE, deps.settings.pepper),
            reason=SuppressionReason.OPPOSITION,
            created_at=clock.now(),
        )
    )
    run(db_session.flush())

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert ler_verificacao(deps, db_session, run, ContactType.PHONE, FONE) is None
    assert not any(k.startswith("phone.status.") for k in resultado.counters)


def test_resultado_pago_vigente_nao_e_rebaixado(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    email = "contato@exemplo.example"
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.EMAIL, email, ContactOrigin.IMPORT)]
    )
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=email,
            status=EmailCheckStatus.DELIVERABLE,
            provider="fake",
            expires_at=clock.now() + timedelta(days=10),
            metadata_minimized={"stage": "provider"},
        ),
        clock.now(),
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert resultado.outcome == StepOutcome.SKIPPED
    linha = ler_verificacao(deps, db_session, run, ContactType.EMAIL, email)
    assert linha is not None
    assert linha.status == EmailCheckStatus.DELIVERABLE
    assert linha.provider == "fake"


def test_log_nao_traz_telefone_nem_contador_t6(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    log_lines: list[str],
) -> None:
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.PHONE, FONE, ContactOrigin.IMPORT)]
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    texto = "\n".join(log_lines)
    assert "5511999998888" not in texto
    assert "99999-8888" not in texto
    assert not any(k.startswith("t6.") for k in resultado.counters)


# --- ValidateFreeHandler: ramo de e-mail (T6-14) -----------------------------------------------


def _valor(
    deps: Deps, db_session: Any, run: Callable[..., Any], tipo: ContactType, valor: str
) -> Any:
    """Linha de `contact_checks` do valor (atalho para as asserções de e-mail)."""
    return ler_verificacao(deps, db_session, run, tipo, valor)


def test_tres_emails_do_mesmo_dominio_fazem_uma_consulta(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    emails = ["contato@exemplo.example", "vendas@exemplo.example", "rh@exemplo.example"]
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [(ContactType.EMAIL, e, ContactOrigin.IMPORT) for e in emails],
    )
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert fakes.dns.mx_calls == [DOMINIO]
    for email in emails:
        linha = _valor(deps, db_session, run, ContactType.EMAIL, email)
        assert linha is not None
        assert linha.status == EmailCheckStatus.NOT_CHECKED
        assert linha.provider == "local"
        assert linha.metadata_minimized == {"stage": "free_passed"}
    assert resultado.counters == {"email.status.not_checked": 3}
    assert resultado.outcome == StepOutcome.DONE
    assert resultado.next_step == Step.VALIDATE_PAID


def test_origens_diferentes_do_mesmo_dominio_geram_linhas_iguais(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [
            (ContactType.EMAIL, "cadastro@exemplo.example", ContactOrigin.REGISTRY),
            (ContactType.EMAIL, "vendas@exemplo.example", ContactOrigin.IMPORT),
        ],
    )
    publica_contato_no_site(
        deps, db_session, run, "joao.silva@exemplo.example", DOMINIO, looks_personal=True
    )
    publica_contato_no_site(
        deps, db_session, run, "ana@exemplo.example", DOMINIO, deobfuscated=True
    )
    confirma_dominio(deps, db_session, run, ctx.companies[EMPRESA], DOMINIO)
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    # cada leitura invalida as linhas anteriores (expire_all): guarda os campos já lidos
    campos = []
    for valor in [
        "cadastro@exemplo.example",
        "vendas@exemplo.example",
        "joao.silva@exemplo.example",
        "ana@exemplo.example",
    ]:
        linha = _valor(deps, db_session, run, ContactType.EMAIL, valor)
        assert linha is not None
        campos.append((linha.provider, linha.expires_at, frozenset(linha.metadata_minimized)))
    assert len({provider for provider, _, _ in campos}) == 1
    assert len({expira for _, expira, _ in campos}) == 1
    assert len({chaves for _, _, chaves in campos}) == 1
    assert fakes.dns.mx_calls == [DOMINIO]
    assert resultado.counters == {"email.status.not_checked": 4}


def test_mesmo_valor_registry_e_site_confirmado_vira_uma_linha(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    valor = "contato@exemplo.example"
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [(ContactType.EMAIL, valor, ContactOrigin.REGISTRY)],
    )
    publica_contato_no_site(deps, db_session, run, valor, DOMINIO)
    confirma_dominio(deps, db_session, run, ctx.companies[EMPRESA], DOMINIO)
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    assert _valor(deps, db_session, run, ContactType.EMAIL, valor) is not None
    assert resultado.counters == {"email.status.not_checked": 1}


def test_sintaxe_invalida_grava_so_o_estagio_syntax_sem_dns(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [(ContactType.EMAIL, "sem-arroba", ContactOrigin.IMPORT)],
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    linha = _valor(deps, db_session, run, ContactType.EMAIL, "sem-arroba")
    assert linha is not None
    assert linha.status == EmailCheckStatus.SYNTAX_INVALID
    assert linha.metadata_minimized == {"stage": "syntax"}
    assert fakes.dns.mx_calls == []
    assert resultado.counters == {"email.status.syntax_invalid": 1}


@pytest.mark.parametrize(
    ("dominio", "mx", "motivo"),
    [("nullmx.example", MxStatus.NULL_MX, "null_mx"), ("vazio.example", MxStatus.NO_MX, "no_mx")],
)
def test_mx_sem_entrega_grava_domain_invalid_com_motivo(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    dominio: str,
    mx: MxStatus,
    motivo: str,
) -> None:
    valor = f"contato@{dominio}"
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.EMAIL, valor, ContactOrigin.IMPORT)]
    )
    fakes.dns.set_mx_status(dominio, mx)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    linha = _valor(deps, db_session, run, ContactType.EMAIL, valor)
    assert linha is not None
    assert linha.status == EmailCheckStatus.DOMAIN_INVALID
    assert linha.metadata_minimized == {"stage": "domain", "reason": motivo}
    assert resultado.counters == {"email.status.domain_invalid": 1}


def test_dominio_recusado_pelo_repositorio_vira_domain_invalid_sem_dns(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `normalize_fqdn` recusa só nomes fora de convenção de teste; o dublê recusa o nome
    # como o repositório faria (ValueError), sem depender de TLD real.
    from app.services.email_validation import free_checks

    original = free_checks.get_or_create_domain

    async def recusa(session: Any, raw: str) -> Any:
        if raw == "recusado.example":
            raise ValueError("invalid fqdn")
        return await original(session, raw)

    monkeypatch.setattr(free_checks, "get_or_create_domain", recusa)
    valor = "contato@recusado.example"
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.EMAIL, valor, ContactOrigin.IMPORT)]
    )

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    linha = _valor(deps, db_session, run, ContactType.EMAIL, valor)
    assert linha is not None
    assert linha.status == EmailCheckStatus.DOMAIN_INVALID
    assert linha.metadata_minimized == {"stage": "domain", "reason": "no_mx"}
    assert fakes.dns.mx_calls == []
    assert resultado.counters == {"email.status.domain_invalid": 1}


def test_dns_temporario_grava_o_outro_dominio_e_so_depois_pede_nova_tentativa(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [
            (ContactType.EMAIL, "contato@instavel.example", ContactOrigin.IMPORT),
            (ContactType.EMAIL, "vendas@exemplo.example", ContactOrigin.IMPORT),
        ],
    )
    fakes.dns.set_mx_status("instavel.example", MxStatus.TEMPORARY_ERROR)
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    roda_etapa(Step.VALIDATE_FREE, EMPRESA, ctx, deps, handlers, db_session, run)

    assert isinstance(ctx.error, RetryableError)
    assert ctx.error.code == "DNS_TEMPORARY_ERROR"
    assert ctx.result is None
    instavel = _valor(deps, db_session, run, ContactType.EMAIL, "contato@instavel.example")
    assert instavel is not None
    assert instavel.status == EmailCheckStatus.TEMPORARY_ERROR
    assert instavel.metadata_minimized == {"stage": "dns"}
    assert instavel.expires_at == clock.now()
    vendas = _valor(deps, db_session, run, ContactType.EMAIL, "vendas@exemplo.example")
    assert vendas is not None
    assert vendas.status == EmailCheckStatus.NOT_CHECKED


def test_expires_at_segue_a_tabela_da_validade(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [
            (ContactType.EMAIL, "sem-arroba", ContactOrigin.IMPORT),
            (ContactType.EMAIL, "contato@nullmx.example", ContactOrigin.IMPORT),
            (ContactType.EMAIL, "contato@exemplo.example", ContactOrigin.IMPORT),
        ],
    )
    fakes.dns.set_mx_status("nullmx.example", MxStatus.NULL_MX)
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    _etapa(ctx, deps, handlers, db_session, run)

    validade = clock.now() + timedelta(days=deps.settings.email_check_ttl_days)
    for valor in ["sem-arroba", "contato@nullmx.example", "contato@exemplo.example"]:
        linha = _valor(deps, db_session, run, ContactType.EMAIL, valor)
        assert linha is not None
        assert linha.expires_at == validade


def test_segunda_execucao_logo_depois_pula_sem_consulta_nem_escrita(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [(ContactType.EMAIL, "contato@exemplo.example", ContactOrigin.IMPORT)],
    )
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)
    _etapa(ctx, deps, handlers, db_session, run)
    consultas = list(fakes.dns.mx_calls)
    exclusivos = len(_exclusivos(fakes))

    contexto = StepContext(
        job_id=ctx.job_id,
        job_item_id=uuid.uuid4(),
        company_id=ctx.companies[EMPRESA],
        step=Step.VALIDATE_FREE,
        options=JobOptions(),
        attempt=1,
    )
    segunda = run(handlers[Step.VALIDATE_FREE].handle(contexto))

    assert segunda.outcome == StepOutcome.SKIPPED
    assert segunda.counters == {}
    assert fakes.dns.mx_calls == consultas
    assert len(_exclusivos(fakes)) == exclusivos


def test_verificacao_paga_expirada_volta_a_not_checked(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    valor = "contato@exemplo.example"
    _empresa_com(
        ctx, deps, db_session, run, make_company, [(ContactType.EMAIL, valor, ContactOrigin.IMPORT)]
    )
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            status=EmailCheckStatus.DELIVERABLE,
            provider="fake",
            expires_at=clock.now() - timedelta(days=1),
            metadata_minimized={"stage": "provider"},
        ),
        clock.now() - timedelta(days=91),
    )
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    resultado = _etapa(ctx, deps, handlers, db_session, run)

    linha = _valor(deps, db_session, run, ContactType.EMAIL, valor)
    assert linha is not None
    assert linha.status == EmailCheckStatus.NOT_CHECKED
    assert linha.provider == "local"
    assert resultado.outcome == StepOutcome.DONE
    assert resultado.counters == {"email.status.not_checked": 1}


def test_log_nao_traz_o_email_nem_a_parte_local(
    ctx: ScenarioState,
    deps: Deps,
    fakes: Fakes,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
    make_company: Callable[..., Any],
    log_lines: list[str],
) -> None:
    _empresa_com(
        ctx,
        deps,
        db_session,
        run,
        make_company,
        [(ContactType.EMAIL, "contato@exemplo.example", ContactOrigin.IMPORT)],
    )
    fakes.dns.set_mx_status(DOMINIO, MxStatus.HAS_MX)

    _etapa(ctx, deps, handlers, db_session, run)

    texto = "\n".join(log_lines)
    assert "contato@exemplo.example" not in texto
    assert "contato" not in texto
