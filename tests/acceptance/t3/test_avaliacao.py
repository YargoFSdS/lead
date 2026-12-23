"""Steps de `avaliacao.feature` (plano T3-13, R51 e R52).

Os steps só preparam o banco com as fixtures da amostra, chamam `evaluate_domains` e conferem o
`EvalReport`. A função da T3-47 ainda é stub: os cenários que a chamam ficam vermelhos com
`NotImplementedError("T3: evaluate_domains")` até ela existir.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import AppError, PermanentError
from app.core.normalize import normalize_cnpj
from app.domain.constants import OPERATION_MATCH, OPERATION_SEARCH, OPERATION_VERIFY
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    Step,
)
from app.domain.models import EvalReport, JobOptions
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories import job_items as items_repo
from app.repositories import provider_usage as usage_repo
from app.repositories.models import CompanyDomainRow, CompanyRow
from app.repositories.types import LinkDecision, LinkProposal, ProviderUsageCreate
from app.services.domain_discovery.evaluation import evaluate_domains, load_golden
from tests.acceptance.conftest import FIXTURES_DIR, ScenarioState, create_scenario_job
from tests.acceptance.t3.conftest import T3World

scenarios("t3/avaliacao.feature")

GOLDEN_DIR = FIXTURES_DIR / "t3" / "golden"
CHAVE_AMOSTRA = "amostra"
CHAVE_FOTO = "foto_vinculos"
CENTAVOS = Decimal("0.000001")

# Empresas da golden_exemplo.csv usadas pelos cenários (sem vínculo na fixture de decisões).
CNPJ_SEM_VINCULO_COM_DOMINIO = "11.774.544/0001-27"  # clinica-vida.example
CNPJ_SEM_VINCULO_SEM_DOMINIO = "01.641.981/0001-19"  # expected_domain vazio


def _caminho(nome: str) -> Path:
    return GOLDEN_DIR / nome


def _amostra(ctx: ScenarioState) -> Path:
    caminho = ctx.extra.get(CHAVE_AMOSTRA)
    assert isinstance(caminho, Path), "nenhuma amostra rotulada foi definida no cenário"
    return caminho


def _ids_da_amostra(t3: T3World) -> set[uuid.UUID]:
    return set(t3.companies.values())


def _cria_empresa(
    t3: T3World,
    ctx: ScenarioState,
    cnpj: str,
    name: str,
    *,
    make_company: Callable[..., CompanyRow],
    session: AsyncSession,
    run: Callable[..., Any],
    now: Any,
) -> uuid.UUID:
    normalized = normalize_cnpj(cnpj)
    row = make_company(name=name, cnpj=normalized)
    run(companies_repo.set_eligibility(session, row.id, Eligibility.ELIGIBLE, now=now))
    t3.companies[normalized] = row.id
    ctx.companies[name] = row.id
    ctx.cnpjs[name] = normalized
    return row.id


def _domain_id(session: AsyncSession, run: Callable[..., Any], fqdn: str) -> uuid.UUID:
    domain = run(domains_repo.get_or_create_domain(session, fqdn))
    return domain.id


def _decide_vinculo(
    session: AsyncSession,
    run: Callable[..., Any],
    now: Any,
    *,
    company_id: uuid.UUID,
    fqdn: str,
    kind: DomainLinkKind,
    source: DomainSource,
    status: DomainLinkStatus,
    decided_by: DecidedBy,
) -> None:
    domain_id = _domain_id(session, run, fqdn)
    # O LLM só decide sobre candidato existente da zona cinzenta (D2): prepara com a regra.
    run(
        links_repo.propose_link(
            session,
            LinkProposal(company_id=company_id, domain_id=domain_id, kind=kind, source=source),
            now=now,
        )
    )
    if decided_by is DecidedBy.LLM:
        _aplica(
            session,
            run,
            now,
            company_id,
            domain_id,
            kind,
            source,
            DecidedBy.RULE,
            DomainLinkStatus.REVIEW_REQUIRED,
            fqdn,
        )
    _aplica(session, run, now, company_id, domain_id, kind, source, decided_by, status, fqdn)


def _aplica(
    session: AsyncSession,
    run: Callable[..., Any],
    now: Any,
    company_id: uuid.UUID,
    domain_id: uuid.UUID,
    kind: DomainLinkKind,
    source: DomainSource,
    decided_by: DecidedBy,
    status: DomainLinkStatus,
    fqdn: str,
) -> None:
    decision = LinkDecision(
        company_id=company_id,
        domain_id=domain_id,
        kind=kind,
        source=source,
        status=status,
        decided_by=decided_by,
    )
    applied = run(links_repo.decide_link(session, decision, now=now))
    assert applied, f"decisão do vínculo com {fqdn} não foi aplicada"


async def _foto_dos_vinculos(
    session: AsyncSession, company_ids: set[uuid.UUID]
) -> list[tuple[str, str, str | None, Any]]:
    """(id, status, decided_by, checked_at) de cada vínculo das empresas da amostra."""
    await session.flush()
    session.expire_all()
    rows = (
        await session.execute(
            select(CompanyDomainRow).where(CompanyDomainRow.company_id.in_(company_ids))
        )
    ).scalars()
    return sorted(
        (
            str(row.id),
            str(row.status),
            None if row.decided_by is None else str(row.decided_by),
            row.checked_at,
        )
        for row in rows
    )


# ---------------------------------------------------------------- Dado


@given(parsers.re(r'^a amostra rotulada "(?P<arquivo>[^"]*)" com (?P<n>\d+) empresas importadas$'))
def _dado_amostra_importada(
    arquivo: str,
    n: str,
    t3: T3World,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    caminho = _caminho(arquivo)
    ctx.extra[CHAVE_AMOSTRA] = caminho
    linhas = load_golden(caminho)
    assert len(linhas) == int(n), "a amostra tem número de empresas diferente do cenário"
    for linha in linhas:
        _cria_empresa(
            t3,
            ctx,
            linha.cnpj,
            f"amostra-{linha.line}",
            make_company=make_company,
            session=db_session,
            run=run,
            now=clock.now(),
        )


@given(parsers.re(r'^a amostra rotulada "(?P<arquivo>[^"]*)"$'))
def _dado_amostra(arquivo: str, ctx: ScenarioState) -> None:
    ctx.extra[CHAVE_AMOSTRA] = _caminho(arquivo)


@given(parsers.re(r'^as decisões de domínio da fixture "(?P<nome>[^"]*)" aplicadas ao banco$'))
def _dado_decisoes_aplicadas(
    nome: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    dados = json.loads((GOLDEN_DIR / nome).read_text(encoding="utf-8"))
    for vinculo in dados["vinculos"]:
        _decide_vinculo(
            db_session,
            run,
            clock.now(),
            company_id=t3.companies[normalize_cnpj(vinculo["cnpj"])],
            fqdn=vinculo["fqdn"],
            kind=DomainLinkKind[vinculo["kind"]],
            source=DomainSource[vinculo["source"]],
            status=DomainLinkStatus[vinculo["status"]],
            decided_by=DecidedBy[vinculo["decided_by"]],
        )
    for estado in dados["estados"]:
        run(
            companies_repo.set_domain_state(
                db_session,
                t3.companies[normalize_cnpj(estado["cnpj"])],
                CompanyDomainState[estado["domain_state"]],
                now=clock.now(),
                force=True,
            )
        )


@given(
    parsers.re(r'^o uso de busca e de matcher dos jobs da amostra soma "(?P<valor>[^"]*)" dólar$')
)
def _dado_uso_de_provedores(
    valor: str,
    t3: T3World,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    create_scenario_job(ctx, db_session, run, clock.now(), options=JobOptions())
    empresas = sorted(_ids_da_amostra(t3), key=str)
    run(
        items_repo.enqueue_items(
            db_session, ctx.job_id, empresas, Step.DOMAIN_FREE, now=clock.now()
        )
    )
    total = Decimal(valor)
    metade = (total / 2).quantize(CENTAVOS)
    for operacao, custo in ((OPERATION_SEARCH, metade), (OPERATION_MATCH, total - metade)):
        run(
            usage_repo.record_usage(
                db_session,
                ProviderUsageCreate(
                    job_id=ctx.job_id,
                    provider="fake",
                    operation=operacao,
                    units=1,
                    estimated_cost_usd=custo,
                ),
                now=clock.now(),
            )
        )
    # Outra operação, de outro valor: não entra no custo da R51.
    run(
        usage_repo.record_usage(
            db_session,
            ProviderUsageCreate(
                job_id=ctx.job_id,
                provider="fake",
                operation=OPERATION_VERIFY,
                units=1,
                estimated_cost_usd=Decimal("0.30"),
            ),
            now=clock.now(),
        )
    )


@given(
    parsers.re(
        r"^um vínculo CONFIRMED decidido por (?P<quem>HUMAN|RULE) "
        r"é acrescentado para uma empresa da amostra(?P<sem> sem domínio esperado)?$"
    )
)
def _dado_vinculo_acrescentado(
    quem: str,
    sem: str | None,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    if sem:
        cnpj, fqdn = CNPJ_SEM_VINCULO_SEM_DOMINIO, "dominio-extra.example"
    else:
        cnpj, fqdn = CNPJ_SEM_VINCULO_COM_DOMINIO, "confirmado-humano.example"
    _decide_vinculo(
        db_session,
        run,
        clock.now(),
        company_id=t3.companies[normalize_cnpj(cnpj)],
        fqdn=fqdn,
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.SEARCH,
        status=DomainLinkStatus.CONFIRMED,
        decided_by=DecidedBy[quem],
    )


@given(parsers.re(r"^nenhuma empresa da amostra tem vínculo CONFIRMED$"))
def _dado_sem_confirmado(
    t3: T3World, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    run(db_session.flush())
    db_session.expire_all()
    consulta = select(CompanyDomainRow).where(
        CompanyDomainRow.company_id.in_(_ids_da_amostra(t3)),
        CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
    )
    confirmados = run(db_session.scalars(consulta)).all()
    for vinculo in confirmados:
        run(
            links_repo.decide_link(
                db_session,
                LinkDecision(
                    company_id=vinculo.company_id,
                    domain_id=vinculo.domain_id,
                    kind=vinculo.kind,
                    source=vinculo.source,
                    status=DomainLinkStatus.REJECTED,
                    decided_by=DecidedBy.HUMAN,
                ),
                now=clock.now(),
            )
        )


# ---------------------------------------------------------------- Quando


@when(parsers.re(r"^a avaliação de domínios roda sobre a amostra$"))
def _quando_avaliacao(
    t3: T3World,
    ctx: ScenarioState,
    deps: Deps,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    run(db_session.flush())
    ctx.extra[CHAVE_FOTO] = run(_foto_dos_vinculos(db_session, _ids_da_amostra(t3)))
    ctx.result = None
    ctx.error = None
    try:
        ctx.result = run(evaluate_domains(deps, golden=_amostra(ctx)))
    except AppError as error:
        ctx.error = error


# ---------------------------------------------------------------- Então


def _relatorio(ctx: ScenarioState) -> EvalReport:
    assert isinstance(ctx.result, EvalReport), f"sem relatório; erro: {ctx.error!r}"
    return ctx.result


@then(parsers.re(r"^o relatório informa total (?P<n>\d+)$"))
def _entao_total(n: str, ctx: ScenarioState) -> None:
    assert _relatorio(ctx).total == int(n)


@then(
    parsers.re(
        r"^o relatório informa (?P<a>\d+) confirmados automaticamente e (?P<b>\d+) corretos$"
    )
)
def _entao_confirmados(a: str, b: str, ctx: ScenarioState) -> None:
    relatorio = _relatorio(ctx)
    assert relatorio.auto_confirmed == int(a)
    assert relatorio.auto_confirmed_correct == int(b)


@then(parsers.re(r"^o relatório informa precisão (?P<x>[0-9.]+)$"))
def _entao_precisao(x: str, ctx: ScenarioState) -> None:
    assert _relatorio(ctx).precision == pytest.approx(float(x))


@then(parsers.re(r"^o relatório informa precisão ausente$"))
def _entao_precisao_ausente(ctx: ScenarioState) -> None:
    assert _relatorio(ctx).precision is None


@then(parsers.re(r"^o relatório informa cobertura (?P<x>[0-9.]+)$"))
def _entao_cobertura(x: str, ctx: ScenarioState) -> None:
    assert _relatorio(ctx).coverage == pytest.approx(float(x))


@then(parsers.re(r"^o relatório informa fração em revisão (?P<x>[0-9.]+)$"))
def _entao_fracao_revisao(x: str, ctx: ScenarioState) -> None:
    assert _relatorio(ctx).review_fraction == pytest.approx(float(x))


@then(parsers.re(r'^o relatório informa custo "(?P<valor>[^"]*)"$'))
def _entao_custo(valor: str, ctx: ScenarioState) -> None:
    custo = _relatorio(ctx).cost_usd
    assert isinstance(custo, Decimal)
    assert custo == Decimal(valor)


@then(parsers.re(r"^nenhum vínculo da amostra foi alterado$"))
def _entao_vinculos_intactos(
    t3: T3World, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    depois = run(_foto_dos_vinculos(db_session, _ids_da_amostra(t3)))
    assert depois == ctx.extra[CHAVE_FOTO]


@then(parsers.re(r'^a avaliação falha com erro definitivo "(?P<codigo>[^"]*)"$'))
def _entao_falha_definitiva(codigo: str, ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, PermanentError), f"esperava erro definitivo, veio {ctx.error!r}"
    assert ctx.error.code == codigo


@then(parsers.re(r"^a mensagem do erro cita a linha (?P<n>\d+)$"))
def _entao_mensagem_cita_linha(n: str, ctx: ScenarioState) -> None:
    assert ctx.error is not None
    assert f"linha {n}" in str(ctx.error)


@then(parsers.re(r'^a mensagem do erro não contém "(?P<sentinela>[^"]*)"$'))
def _entao_mensagem_sem_sentinela(sentinela: str, ctx: ScenarioState) -> None:
    assert ctx.error is not None
    assert sentinela not in str(ctx.error)
