"""Testes com banco do handler da etapa REGISTRY (spec 02 Parte II §8; R12, R13, R16; plano T2-12).

Síncronos, com `run`. Os cenários de `etapa_registry.feature` ficam em `test_etapa_registry.py`;
aqui, os casos da tabela de R12, a idempotência, a contagem de contatos, R13 e o log.
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermanentError
from app.core.normalize import cnpj_is_head
from app.domain.deps import Deps
from app.domain.enums import ContactOrigin, Eligibility, RegistryStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepContext
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories import registry as registry_repo
from app.repositories.models import CompanyRow, ProviderUsageRow
from app.repositories.types import RegistryRecordUpsert
from app.services.registry.handler import RegistryStepHandler
from tests.acceptance.conftest import ScenarioState, save_company_contact
from tests.acceptance.t2.conftest import T2State, roda_registry
from tests.conftest import TEST_NOW, Fakes
from tests.fixtures.cnpj import CnpjFactory

_SNAPSHOT = "2026-12"
FISCAL = "fiscal@empresa.example"


def _empresa(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj: str,
) -> CompanyRow:
    """Empresa criada em `TEST_NOW`, registrada no `ctx` pelo CNPJ (convenção da T2)."""
    company = make_company(name=cnpj, cnpj=cnpj)
    ctx.companies[cnpj] = company.id
    ctx.cnpjs[cnpj] = cnpj
    t2.current_cnpj = cnpj
    return company


def _registro(
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj: str,
    status: RegistryStatus,
    *,
    is_head: bool | None = None,
) -> None:
    registro = RegistryRecordUpsert(
        cnpj=cnpj,
        status=status,
        status_date=None,
        is_head=cnpj_is_head(cnpj) if is_head is None else is_head,
        legal_nature_code=None,
        cnae_main=None,
        email_domain=None,
        email_domain_kind=None,
        snapshot=_SNAPSHOT,
    )
    run(registry_repo.bulk_upsert_registry_records(db_session, [registro], now=TEST_NOW))


def _sentinela_de_carga(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory, quando: Any
) -> None:
    """Um registro de outro CNPJ só para existir uma última carga em `quando`."""
    registro = RegistryRecordUpsert(
        cnpj=cnpj_factory.numeric(),
        status=RegistryStatus.ACTIVE,
        status_date=None,
        is_head=True,
        legal_nature_code=None,
        cnae_main=None,
        email_domain=None,
        email_domain_kind=None,
        snapshot=_SNAPSHOT,
    )
    run(registry_repo.bulk_upsert_registry_records(db_session, [registro], now=quando))


def _situacao_da_empresa(
    db_session: AsyncSession, run: Callable[..., Any], company_id: uuid.UUID
) -> CompanyRow:
    db_session.expire_all()
    company = run(companies_repo.get_company(db_session, company_id))
    assert company is not None
    return company


def _decidido(log_lines: list[str]) -> list[dict[str, Any]]:
    registros = [json.loads(linha) for linha in log_lines]
    return [r for r in registros if r.get("event") == "registry.step.decided"]


@pytest.mark.R12
@pytest.mark.parametrize(
    "status",
    [RegistryStatus.SUSPENDED, RegistryStatus.UNFIT, RegistryStatus.CLOSED, RegistryStatus.VOID],
)
def test_registro_inativo_vira_ineligible_sem_proximo_passo(
    status: RegistryStatus,
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, status)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    assert ctx.result.outcome is StepOutcome.DONE
    assert ctx.result.next_step is None
    assert ctx.result.counters == {"registry.inactive": 1}
    empresa = _situacao_da_empresa(db_session, run, ctx.companies[cnpj])
    assert empresa.eligibility is Eligibility.INELIGIBLE


@pytest.mark.R12
def test_registro_ativo_vira_eligible_com_domain_free(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.ACTIVE)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    assert ctx.result.outcome is StepOutcome.DONE
    assert ctx.result.next_step is Step.DOMAIN_FREE
    assert ctx.result.counters == {"registry.active": 1}
    empresa = _situacao_da_empresa(db_session, run, ctx.companies[cnpj])
    assert empresa.eligibility is Eligibility.ELIGIBLE


@pytest.mark.R12
def test_registro_inativo_volta_a_eligible_quando_snapshot_novo_traz_ativo(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    company = _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.SUSPENDED)
    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)
    assert _situacao_da_empresa(db_session, run, company.id).eligibility is Eligibility.INELIGIBLE

    _registro(db_session, run, cnpj, RegistryStatus.ACTIVE)
    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    assert ctx.result.outcome is StepOutcome.DONE
    assert ctx.result.next_step is Step.DOMAIN_FREE
    assert _situacao_da_empresa(db_session, run, company.id).eligibility is Eligibility.ELIGIBLE


@pytest.mark.R12
def test_sem_registro_e_sem_carga_levanta_snapshot_missing(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    company = _empresa(t2, ctx, make_company, cnpj)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert isinstance(ctx.error, PermanentError)
    assert ctx.error.code == "REGISTRY_SNAPSHOT_MISSING"
    assert ctx.error.retryable is False
    assert str(ctx.error) == ""
    assert _situacao_da_empresa(db_session, run, company.id).eligibility is Eligibility.PENDING


@pytest.mark.R12
def test_sem_registro_com_empresa_posterior_a_carga_levanta_load_stale(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    company = _empresa(t2, ctx, make_company, cnpj)
    _sentinela_de_carga(db_session, run, cnpj_factory, TEST_NOW - timedelta(hours=1))

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert isinstance(ctx.error, PermanentError)
    assert ctx.error.code == "REGISTRY_LOAD_STALE"
    assert ctx.error.retryable is False
    assert _situacao_da_empresa(db_session, run, company.id).eligibility is Eligibility.PENDING


@pytest.mark.R12
def test_sem_registro_com_empresa_anterior_a_carga_vira_not_in_registry(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    company = _empresa(t2, ctx, make_company, cnpj)
    # carga no mesmo instante da empresa: `created_at == última carga` conta como anterior
    _sentinela_de_carga(db_session, run, cnpj_factory, TEST_NOW)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    assert ctx.result.outcome is StepOutcome.DONE
    assert ctx.result.next_step is None
    assert ctx.result.counters == {"registry.not_found": 1}
    assert (
        _situacao_da_empresa(db_session, run, company.id).eligibility is Eligibility.NOT_IN_REGISTRY
    )


@pytest.mark.R12
def test_segunda_execucao_devolve_skipped_sem_gravar(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    company = _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.ACTIVE)
    antigo = TEST_NOW - timedelta(days=1)
    run(
        db_session.execute(
            update(CompanyRow).where(CompanyRow.id == company.id).values(updated_at=antigo)
        )
    )

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)
    primeiro = ctx.result
    assert primeiro.outcome is StepOutcome.DONE
    assert _situacao_da_empresa(db_session, run, company.id).updated_at == TEST_NOW

    # a segunda execução reaproveita o item já reservado (`t2.item`)
    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    assert ctx.result.outcome is StepOutcome.SKIPPED
    assert ctx.result.next_step is primeiro.next_step is Step.DOMAIN_FREE
    assert ctx.result.counters == primeiro.counters == {"registry.active": 1}
    assert _situacao_da_empresa(db_session, run, company.id).updated_at == TEST_NOW


@pytest.mark.R12
def test_contadores_de_contato_so_para_eligible_e_so_origem_registry(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.ACTIVE)
    save_company_contact(
        ctx, "fiscal@empresa.example", cnpj, ContactOrigin.REGISTRY, db_session, run
    )
    save_company_contact(ctx, "+552130000000", cnpj, ContactOrigin.REGISTRY, db_session, run)
    save_company_contact(ctx, "+552130000001", cnpj, ContactOrigin.REGISTRY, db_session, run)
    save_company_contact(ctx, "outro@empresa.example", cnpj, ContactOrigin.IMPORT, db_session, run)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)
    assert ctx.result.outcome is StepOutcome.DONE
    assert ctx.result.counters == {
        "registry.active": 1,
        "registry.contacts_email": 1,
        "registry.contacts_phone": 2,
    }

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)
    assert ctx.result.outcome is StepOutcome.SKIPPED
    assert ctx.result.counters == {
        "registry.active": 1,
        "registry.contacts_email": 1,
        "registry.contacts_phone": 2,
    }


@pytest.mark.R12
def test_contadores_de_contato_ausentes_quando_inelegivel(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.CLOSED)
    save_company_contact(
        ctx, "fiscal@empresa.example", cnpj, ContactOrigin.REGISTRY, db_session, run
    )

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.result.counters == {"registry.inactive": 1}


@pytest.mark.R13
def test_etapa_nao_chama_provedor_nem_rede_nem_provider_usage(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
    handlers: dict[Step, StepHandler],
    fakes: Fakes,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.ACTIVE)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    for campo in dataclasses.fields(fakes):
        fake = getattr(fakes, campo.name)
        assert not getattr(fake, "calls", []), campo.name
    assert not fakes.budget.charges
    assert t2.network_attempts == 0
    total = run(db_session.scalar(select(func.count()).select_from(ProviderUsageRow)))
    assert total == 0


@pytest.mark.R16
def test_handler_e_da_etapa_registry(deps: Deps) -> None:
    assert RegistryStepHandler(deps).step is Step.REGISTRY


@pytest.mark.R16
def test_log_decided_marca_divergencia_de_matriz_sem_cnpj(
    t2: T2State,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
    log_lines: list[str],
) -> None:
    cnpj = "11222333000262"  # filial: a empresa não é matriz
    company = _empresa(t2, ctx, make_company, cnpj)
    _registro(db_session, run, cnpj, RegistryStatus.ACTIVE, is_head=True)

    roda_registry(t2, ctx, cnpj, handlers, db_session, run, clock)

    assert ctx.error is None
    decididos = _decidido(log_lines)
    assert len(decididos) == 1
    evento = decididos[0]
    assert evento["company_id"] == str(company.id)
    assert evento["eligibility"] == "ELIGIBLE"
    assert evento["outcome"] == "DONE"
    assert evento["is_head_mismatch"] is True
    assert evento["contacts_email"] == 0
    assert evento["contacts_phone"] == 0
    assert not any(cnpj in linha or "11.222.333/0002-62" in linha for linha in log_lines)


@pytest.mark.R12
def test_empresa_inexistente_levanta_company_not_found(deps: Deps, run: Callable[..., Any]) -> None:
    contexto = StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        step=Step.REGISTRY,
        options=JobOptions(),
        attempt=1,
    )

    with pytest.raises(PermanentError) as info:
        run(RegistryStepHandler(deps).handle(contexto))

    assert info.value.code == "REGISTRY_COMPANY_NOT_FOUND"
    assert info.value.retryable is False
