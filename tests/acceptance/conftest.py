"""Steps compartilhados (spec 00, §9.2); cada um levanta NotImplementedError até a tarefa citada."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, then, when
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import AppError, PermanentError
from app.core.normalize import (
    cnpj_is_head,
    is_free_email_domain,
    normalize_cnpj,
    normalize_email,
)
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    EmailCheckStatus,
    EmailDomainKind,
    FetchStatus,
    ImportKind,
    JobItemStatus,
    JobStatus,
    MatchDecision,
    RegistryStatus,
    SharedReason,
    Step,
    StepOutcome,
    SuppressionReason,
)
from app.domain.models import JobOptions, SearchResult, StepContext, StepResult
from app.providers.fakes import FakeStepHandler
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories import registry as registry_repo
from app.repositories import suppression as suppression_repo
from app.repositories.models import (
    CompanyDomainRow,
    CompanyRow,
    ContactRow,
    JobItemRow,
    ProviderUsageRow,
)
from app.repositories.types import (
    CompanyUpsert,
    ContactUpsert,
    JobCreate,
    LinkDecision,
    LinkProposal,
    RegistryRecordUpsert,
)
from app.worker.runner import run_until_idle
from tests.conftest import TEST_NOW, Fakes
from tests.fixtures.cnpj import CnpjFactory

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
TEST_PEPPER = b"pepper-de-teste"


def stub_handler(step: Step, handlers: dict[Step, Any]) -> FakeStepHandler:
    """Troca `handlers[step]` por um `FakeStepHandler` (reaproveita o já trocado)."""
    current = handlers[step]
    if not isinstance(current, FakeStepHandler):
        current = FakeStepHandler(step)
        handlers[step] = current
    return current


@dataclass
class ScenarioState:
    """Estado mutável de um cenário (campos de §9.2)."""

    companies: dict[str, Any] = field(default_factory=dict)
    cnpjs: dict[str, str] = field(default_factory=dict)
    import_id: Any = None
    job_id: Any = None
    result: Any = None
    error: Any = None
    processed: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@pytest.fixture
def ctx() -> ScenarioState:
    return ScenarioState()


def _register(ctx: ScenarioState, nome: str, row: CompanyRow) -> None:
    ctx.companies[nome] = row.id
    ctx.cnpjs[nome] = row.cnpj


@given(parsers.parse('a empresa "{nome}" com CNPJ "{cnpj}"'))
def _given_1(
    nome: str, cnpj: str, ctx: ScenarioState, make_company: Callable[..., CompanyRow]
) -> None:
    _register(ctx, nome, make_company(name=nome, cnpj=normalize_cnpj(cnpj)))


@given(parsers.parse('a empresa "{nome}" com um CNPJ válido'))
def _given_2(
    nome: str,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    _register(ctx, nome, make_company(name=nome, cnpj=cnpj_factory.numeric()))


@given(parsers.parse('a empresa "{nome}" com um CNPJ alfanumérico válido'))
def _given_3(
    nome: str,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    _register(ctx, nome, make_company(name=nome, cnpj=cnpj_factory.alphanumeric()))


@given(parsers.parse('a filial "{nome}" da mesma raiz de "{matriz}"'))
def _given_4(
    nome: str,
    matriz: str,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    used = set(ctx.cnpjs.values())
    order = 2
    while (cnpj := cnpj_factory.branch_of(ctx.cnpjs[matriz], f"{order:04d}")) in used:
        order += 1
    _register(ctx, nome, make_company(name=nome, cnpj=cnpj))


REGISTRY_SNAPSHOT = "2026-11"


def _registry_record(
    ctx: ScenarioState,
    nome: str,
    run: Callable[..., Any],
    session: AsyncSession,
    *,
    status: RegistryStatus = RegistryStatus.ACTIVE,
    email_domain: str | None = None,
) -> None:
    """Grava (ou regrava) o `registry_records` da empresa, no snapshot fixo dos cenários."""
    cnpj = ctx.cnpjs[nome]
    current = run(registry_repo.get_registry_record(session, cnpj))
    keep = email_domain is None and current is not None
    domain = current.email_domain if keep and current else email_domain
    kind = current.email_domain_kind if keep and current else None
    if email_domain is not None:
        kind = (
            EmailDomainKind.FREE_PROVIDER
            if is_free_email_domain(email_domain)
            else EmailDomainKind.CORPORATE
        )
    record = RegistryRecordUpsert(
        cnpj=cnpj,
        status=status,
        status_date=None,
        is_head=cnpj_is_head(cnpj),
        legal_nature_code=None,
        cnae_main=None,
        email_domain=domain,
        email_domain_kind=kind,
        snapshot=REGISTRY_SNAPSHOT,
    )
    run(registry_repo.bulk_upsert_registry_records(session, [record], now=TEST_NOW))
    eligibility = (
        Eligibility.ELIGIBLE if status == RegistryStatus.ACTIVE else Eligibility.INELIGIBLE
    )
    run(companies_repo.set_eligibility(session, ctx.companies[nome], eligibility, now=TEST_NOW))


@given(parsers.parse('a empresa "{nome}" está ativa no cadastro'))
def _given_5(
    nome: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _registry_record(ctx, nome, run, db_session)


@given(parsers.parse('a empresa "{nome}" está com situação {status} no cadastro'))
def _given_6(
    nome: str, status: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _registry_record(ctx, nome, run, db_session, status=RegistryStatus(status))


@given(parsers.parse('o cadastro informa o domínio de e-mail "{fqdn}" para a empresa "{nome}"'))
def _given_7(
    fqdn: str, nome: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    current = run(registry_repo.get_registry_record(db_session, ctx.cnpjs[nome]))
    status = current.status if current is not None else RegistryStatus.ACTIVE
    _registry_record(ctx, nome, run, db_session, status=status, email_domain=fqdn)


@given(parsers.parse('o domínio "{fqdn}" cadastrado'))
def _given_8(fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    run(domains_repo.get_or_create_domain(db_session, fqdn))


def propose_candidate(
    ctx: ScenarioState,
    nome: str,
    fqdn: str,
    source: str,
    session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    """`get_or_create_domain` + `propose_link` (`kind = WEBSITE`); usado também pelo `Quando`."""
    domain = run(domains_repo.get_or_create_domain(session, fqdn))
    proposal = LinkProposal(
        company_id=ctx.companies[nome],
        domain_id=domain.id,
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource(source),
    )
    run(links_repo.propose_link(session, proposal, now=TEST_NOW))


def website_link(
    ctx: ScenarioState, nome: str, fqdn: str, session: AsyncSession, run: Callable[..., Any]
) -> CompanyDomainRow:
    domain = run(domains_repo.get_domain_by_fqdn(session, fqdn))
    assert domain is not None, f"domínio {fqdn} não existe"
    link = run(links_repo.get_link(session, ctx.companies[nome], domain.id, DomainLinkKind.WEBSITE))
    assert link is not None, f"sem vínculo de {nome} com {fqdn}"
    return link  # type: ignore[no-any-return]


@given(parsers.parse('o candidato "{fqdn}" de origem {source} para a empresa "{nome}"'))
def _given_9(
    fqdn: str,
    source: str,
    nome: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    propose_candidate(ctx, nome, fqdn, source, db_session, run)


def decide_for(
    ctx: ScenarioState,
    nome: str,
    fqdn: str,
    status: str,
    decided_by: str,
    session: AsyncSession,
    run: Callable[..., Any],
    now: datetime,
) -> bool:
    """`get_or_create_domain` + `decide_link` (`kind = WEBSITE`, `HEURISTIC`); sem recálculo."""
    domain = run(domains_repo.get_or_create_domain(session, fqdn))
    decision = LinkDecision(
        company_id=ctx.companies[nome],
        domain_id=domain.id,
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.HEURISTIC,
        status=DomainLinkStatus(status),
        decided_by=DecidedBy(decided_by),
    )
    return bool(run(links_repo.decide_link(session, decision, now=now)))


@given(parsers.parse('o domínio "{fqdn}" confirmado para a empresa "{nome}"'))
def _given_10(
    fqdn: str,
    nome: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    propose_candidate(ctx, nome, fqdn, "INFORMED", db_session, run)
    decide_for(ctx, nome, fqdn, "CONFIRMED", "RULE", db_session, run, clock.now())
    run(links_repo.recompute_company_domain_state(db_session, ctx.companies[nome], now=clock.now()))


@given(parsers.parse('o vínculo da empresa "{nome}" com "{fqdn}" foi {status} por {decided_by}'))
def _given_11(
    nome: str,
    fqdn: str,
    status: str,
    decided_by: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    now = clock.now()
    propose_candidate(ctx, nome, fqdn, "HEURISTIC", db_session, run)
    if decided_by == "LLM":  # o LLM só decide sobre o que a regra pôs em revisão (ADR-0007, D2)
        assert decide_for(ctx, nome, fqdn, "REVIEW_REQUIRED", "RULE", db_session, run, now)
    assert decide_for(ctx, nome, fqdn, status, decided_by, db_session, run, now), (
        "preparação inválida"
    )
    run(links_repo.recompute_company_domain_state(db_session, ctx.companies[nome], now=now))


@given(parsers.parse('o domínio "{fqdn}" é compartilhado'))
def _given_12(
    fqdn: str, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    domain = run(domains_repo.get_or_create_domain(db_session, fqdn))
    run(domains_repo.mark_shared(db_session, domain.id, SharedReason.MANUAL, now=clock.now()))


def contact_type_of(valor: str) -> ContactType:
    return ContactType.EMAIL if "@" in valor else ContactType.PHONE


def save_company_contact(
    ctx: ScenarioState,
    valor: str,
    nome: str,
    origin: ContactOrigin,
    session: AsyncSession,
    run: Callable[..., Any],
) -> Any:
    """`upsert_contact` de contato da empresa; devolve o `id` ou `None` (suprimido)."""
    data = ContactUpsert(
        type=contact_type_of(valor),
        normalized_value=valor,
        origin=origin,
        company_id=ctx.companies[nome],
    )
    return run(contacts_repo.upsert_contact(session, data, pepper=TEST_PEPPER, now=TEST_NOW))


def save_site_contact(
    valor: str,
    fqdn: str,
    session: AsyncSession,
    run: Callable[..., Any],
    *,
    looks_personal: bool = False,
    deobfuscated: bool = False,
) -> Any:
    domain = run(domains_repo.get_or_create_domain(session, fqdn))
    data = ContactUpsert(
        type=contact_type_of(valor),
        normalized_value=valor,
        origin=ContactOrigin.SITE,
        domain_id=domain.id,
        looks_personal=looks_personal,
        deobfuscated=deobfuscated,
    )
    return run(contacts_repo.upsert_contact(session, data, pepper=TEST_PEPPER, now=TEST_NOW))


@given(parsers.parse('o contato "{valor}" importado para a empresa "{nome}"'))
def _given_13(
    valor: str, nome: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    save_company_contact(ctx, valor, nome, ContactOrigin.IMPORT, db_session, run)


@given(parsers.parse('o contato "{valor}" do cadastro para a empresa "{nome}"'))
def _given_14(
    valor: str, nome: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    save_company_contact(ctx, valor, nome, ContactOrigin.REGISTRY, db_session, run)


@given(parsers.parse('o contato "{valor}" publicado no domínio "{fqdn}"'))
def _given_15(valor: str, fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    save_site_contact(valor, fqdn, db_session, run)


@given(parsers.parse('o valor "{valor}" está na lista de supressão'))
def _given_16(valor: str, fakes: Fakes, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    contact_type = contact_type_of(valor)
    run(
        suppression_repo.add_suppression(
            db_session,
            contact_type=contact_type,
            normalized_value=valor,
            reason=SuppressionReason.OPPOSITION,
            pepper=TEST_PEPPER,
            now=TEST_NOW,
        )
    )
    fakes.suppression.suppress(contact_type, valor)


def ensure_import(
    ctx: ScenarioState, session: AsyncSession, run: Callable[..., Any], now: datetime
) -> Any:
    """Importação de `ctx.import_id`; cria uma `COMPANIES` própria do cenário se ainda não há."""
    if ctx.import_id is None:
        ctx.import_id, _ = run(
            imports_repo.create_import(
                session,
                kind=ImportKind.COMPANIES,
                filename="cenario.csv",
                sha256=uuid.uuid4().hex * 2,
                now=now,
            )
        )
    return ctx.import_id


def create_scenario_job(
    ctx: ScenarioState,
    session: AsyncSession,
    run: Callable[..., Any],
    now: datetime,
    *,
    options: JobOptions,
    budget: str = "10.000000",
) -> None:
    data = JobCreate(
        import_id=ensure_import(ctx, session, run, now),
        options=options,
        budget_usd=Decimal(budget),
    )
    ctx.job_id, _ = run(jobs_repo.create_job(session, data, now=now))


@given(parsers.parse("um job com as opções pagas desligadas"))
def _given_17(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    create_scenario_job(ctx, db_session, run, clock.now(), options=JobOptions())


@given(parsers.parse("um job com busca, IA e verificação de e-mail ligadas"))
def _given_18(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    options = JobOptions(search_enabled=True, llm_enabled=True, email_verification_enabled=True)
    create_scenario_job(ctx, db_session, run, clock.now(), options=options)


@given(parsers.parse('um job com orçamento de "{valor}" dólares'))
def _given_19(
    valor: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    create_scenario_job(ctx, db_session, run, clock.now(), options=JobOptions(), budget=valor)


@given(parsers.parse("o job está {status}"))
def _given_20(
    status: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    run(jobs_repo.set_job_status(db_session, ctx.job_id, JobStatus[status], now=clock.now()))


def find_item(
    ctx: ScenarioState,
    nome: str,
    step: str,
    session: AsyncSession,
    run: Callable[..., Any],
) -> JobItemRow | None:
    """Relê do banco o item `(job, empresa, etapa)` do cenário (ou `None`)."""
    run(session.flush())
    session.expire_all()
    row = run(
        session.scalar(
            select(JobItemRow).where(
                JobItemRow.job_id == ctx.job_id,
                JobItemRow.company_id == ctx.companies[nome],
                JobItemRow.step == Step[step],
            )
        )
    )
    return row  # type: ignore[no-any-return]


@given(parsers.parse('o item {step} da empresa "{nome}" está pendente'))
def _given_21(
    step: str,
    nome: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    run(
        items_repo.enqueue_items(
            db_session, ctx.job_id, [ctx.companies[nome]], Step[step], now=clock.now()
        )
    )


@given(parsers.parse('o item {step} da empresa "{nome}" foi reservado com posse de {n:d} segundos'))
def _given_22(
    step: str,
    nome: str,
    n: int,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    company_id = ctx.companies[nome]
    if find_item(ctx, nome, step, db_session, run) is None:
        run(
            items_repo.enqueue_items(
                db_session, ctx.job_id, [company_id], Step[step], now=clock.now()
            )
        )
    claimed = run(
        items_repo.claim_items(
            db_session, now=clock.now(), limit=1, job_id=ctx.job_id, lease_seconds=n
        )
    )
    assert [(c.company_id, c.step) for c in claimed] == [(company_id, Step[step])]
    ctx.extra["claimed"] = claimed[0]


@given(parsers.parse('o orçamento disponível é de "{valor}" dólares'))
def _given_23(valor: str, fakes: Fakes) -> None:
    fakes.budget.set_limit(Decimal(valor))


@given(parsers.parse('o relógio marca "{iso}"'))
def _given_24(clock: FrozenClock, iso: str) -> None:
    clock.set(datetime.fromisoformat(iso))


@given(parsers.parse("passam {n:d} dias"))
def _given_25(clock: FrozenClock, n: int) -> None:
    clock.advance(timedelta(days=n))


@given(parsers.parse("passam {n:d} segundos"))
def _given_26(clock: FrozenClock, n: int) -> None:
    clock.advance(n)


@given(parsers.parse('a página "{url}" responde com o arquivo "{caminho}"'))
def _given_27(url: str, caminho: str, fakes: Fakes) -> None:
    html = (FIXTURES_DIR / caminho).read_text(encoding="utf-8")
    fakes.fetcher.add_html(url, html)


@given(parsers.parse('a página "{url}" responde com o HTML:'))
def _given_28(url: str, docstring: str, fakes: Fakes) -> None:
    fakes.fetcher.add_html(url, docstring)


@given(parsers.parse('a página "{url}" responde com o status {fetch_status}'))
def _given_29(url: str, fetch_status: str, fakes: Fakes) -> None:
    fakes.fetcher.add_status(url, FetchStatus[fetch_status])


@given(parsers.parse('o DNS resolve "{fqdn}"'))
def _given_30(fqdn: str, fakes: Fakes) -> None:
    fakes.dns.add_host(fqdn)


@given(parsers.parse('o domínio "{fqdn}" tem MX'))
def _given_31(fqdn: str, fakes: Fakes) -> None:
    fakes.dns.add_mx(fqdn)


@given(parsers.parse('a busca por "{trecho}" devolve os resultados:'))
def _given_32(trecho: str, datatable: list[list[str]], fakes: Fakes) -> None:
    header, *rows = datatable
    results = [
        SearchResult(position=i, **dict(zip(header, row, strict=True)))
        for i, row in enumerate(rows, start=1)
    ]
    fakes.search.add_results(trecho, results)


@given(parsers.parse('o matcher decide {decision} para "{fqdn}"'))
def _given_33(decision: str, fqdn: str, fakes: Fakes) -> None:
    fakes.matcher.set_decision(fqdn, MatchDecision[decision])


@given(parsers.parse('o verificador responde {status} para "{email}"'))
def _given_34(status: str, email: str, fakes: Fakes) -> None:
    normalized = normalize_email(email)
    assert normalized is not None
    fakes.email_verifier.set_status(normalized, EmailCheckStatus[status])


@given(
    parsers.parse('a etapa {step} falha com o erro definitivo "{codigo}" para a empresa "{nome}"')
)
def _given_35(
    step: str, codigo: str, nome: str, ctx: ScenarioState, handlers: dict[Step, Any]
) -> None:
    stub = stub_handler(Step[step], handlers)
    stub.set_error(PermanentError("", error_code=codigo), company_id=ctx.companies[nome])


@given(parsers.parse('a etapa {step} devolve SKIPPED propondo {proximo} para a empresa "{nome}"'))
def _given_36(
    step: str, proximo: str, nome: str, ctx: ScenarioState, handlers: dict[Step, Any]
) -> None:
    stub = stub_handler(Step[step], handlers)
    result = StepResult(outcome=StepOutcome.SKIPPED, next_step=Step[proximo])
    stub.set_result(result, company_id=ctx.companies[nome])


def run_worker_step(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, Any],
    session: AsyncSession,
    run: Callable[..., Any],
) -> int:
    """Roda `run_until_idle` sobre o job do cenário e devolve quantos itens executou.

    `make_company` grava as empresas na importação dele e `create_scenario_job` cria a do job:
    antes de semear, as empresas do cenário passam para a importação do job (`upsert_company`).
    """
    job = run(jobs_repo.get_job(session, ctx.job_id)) if ctx.job_id is not None else None
    if job is not None and job.seeded_at is None:
        for company_id in ctx.companies.values():
            row = run(companies_repo.get_company(session, company_id))
            if row is not None and row.import_id != job.import_id:
                run(
                    companies_repo.upsert_company(
                        session,
                        CompanyUpsert(cnpj=row.cnpj, import_id=job.import_id),
                        now=deps.clock.now(),
                    )
                )
        run(session.flush())
    return int(run(run_until_idle(deps, handlers)))


@given(parsers.parse("o worker já processou a fila até esvaziar"))
def _given_37(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    ctx.processed = run_worker_step(ctx, deps, handlers, db_session, run)


@when(parsers.parse('a etapa {step} roda para a empresa "{nome}"'))
def _when_38(
    step: str,
    nome: str,
    ctx: ScenarioState,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    if ctx.job_id is None:
        create_scenario_job(ctx, db_session, run, clock.now(), options=JobOptions())
    # D4: claim_items só entrega item de job RUNNING; create_job cria QUEUED.
    run(
        jobs_repo.set_job_status(
            db_session,
            ctx.job_id,
            JobStatus.RUNNING,
            now=clock.now(),
            expected={JobStatus.QUEUED},
        )
    )
    company_id = ctx.companies[nome]
    run(items_repo.enqueue_items(db_session, ctx.job_id, [company_id], Step[step], now=clock.now()))
    claimed = run(items_repo.claim_items(db_session, now=clock.now(), limit=1, job_id=ctx.job_id))
    assert [(c.company_id, c.step) for c in claimed] == [(company_id, Step[step])]
    item = claimed[0]
    context = StepContext(
        job_id=item.job_id,
        job_item_id=item.id,
        company_id=item.company_id,
        step=item.step,
        options=item.options,
        attempt=1,
    )
    ctx.result = None
    ctx.error = None
    try:
        ctx.result = run(handlers[Step[step]].handle(context))
    except AppError as error:
        ctx.error = error


@when(parsers.parse("o worker processa a fila até esvaziar"))
def _when_39(
    ctx: ScenarioState,
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    ctx.processed = run_worker_step(ctx, deps, handlers, db_session, run)


@then(parsers.parse("nenhuma chamada paga foi registrada"))
def _then_40(fakes: Fakes, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert fakes.search.calls == []
    assert fakes.matcher.calls == []
    assert fakes.email_verifier.calls == []
    assert fakes.budget.charges == []
    run(db_session.flush())
    total = run(db_session.scalar(select(func.count()).select_from(ProviderUsageRow)))
    assert total == 0


@then(parsers.parse('foram registradas {n:d} chamadas de "{operacao}" ao provedor "{provedor}"'))
def _then_41(n: int, operacao: str, provedor: str, fakes: Fakes) -> None:
    found = [c for c in fakes.budget.charges if (c.provider, c.operation) == (provedor, operacao)]
    assert len(found) == n


@then(parsers.parse("o resultado da etapa é {outcome}"))
def _then_42(outcome: str, ctx: ScenarioState) -> None:
    assert ctx.result is not None
    assert ctx.result.outcome == StepOutcome[outcome]


@then(parsers.parse("a próxima etapa proposta é {step}"))
def _then_43(step: str, ctx: ScenarioState) -> None:
    assert ctx.result is not None
    assert ctx.result.next_step == Step[step]


@then(parsers.parse("nenhuma próxima etapa é proposta"))
def _then_44(ctx: ScenarioState) -> None:
    assert ctx.result is not None
    assert ctx.result.next_step is None


@then(parsers.parse('a etapa falha com o erro "{codigo}"'))
def _then_45(codigo: str, ctx: ScenarioState) -> None:
    assert ctx.error is not None
    assert ctx.error.code == codigo


@then(parsers.parse("a etapa não falha"))
def _then_46(ctx: ScenarioState) -> None:
    assert ctx.error is None


@then(parsers.parse('o estado de domínio da empresa "{nome}" é {estado}'))
def _then_47(
    nome: str, estado: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    row = run(companies_repo.get_company(db_session, ctx.companies[nome]))
    assert row is not None
    assert row.domain_state == CompanyDomainState[estado]


@then(parsers.parse('a elegibilidade da empresa "{nome}" é {elegibilidade}'))
def _then_48(
    nome: str,
    elegibilidade: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    row = run(companies_repo.get_company(db_session, ctx.companies[nome]))
    assert row is not None
    assert row.eligibility == Eligibility[elegibilidade]


@then(parsers.parse('o vínculo da empresa "{nome}" com "{fqdn}" fica {status}'))
def _then_49(
    nome: str,
    fqdn: str,
    status: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    assert website_link(ctx, nome, fqdn, db_session, run).status == DomainLinkStatus(status)


@then(parsers.parse('o vínculo da empresa "{nome}" com "{fqdn}" não fica {status}'))
def _then_50(
    nome: str,
    fqdn: str,
    status: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    assert website_link(ctx, nome, fqdn, db_session, run).status != DomainLinkStatus(status)


@then(parsers.parse('a empresa "{nome}" tem {n:d} vínculo com "{fqdn}"'))
def _then_51(
    nome: str,
    n: int,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    domain = run(domains_repo.get_domain_by_fqdn(db_session, fqdn))
    count = 0
    if domain is not None:
        count = run(
            db_session.scalar(
                select(func.count())
                .select_from(CompanyDomainRow)
                .where(
                    CompanyDomainRow.company_id == ctx.companies[nome],
                    CompanyDomainRow.domain_id == domain.id,
                )
            )
        )
    assert count == n


@then(parsers.parse('a origem do vínculo da empresa "{nome}" com "{fqdn}" é {source}'))
def _then_52(
    nome: str,
    fqdn: str,
    source: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    assert website_link(ctx, nome, fqdn, db_session, run).source == DomainSource(source)


@then(parsers.parse('a empresa "{nome}" tem {n:d} contatos'))
def _then_53(
    nome: str, n: int, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    count = run(
        db_session.scalar(
            select(func.count())
            .select_from(ContactRow)
            .where(ContactRow.company_id == ctx.companies[nome])
        )
    )
    assert count == n


@then(parsers.parse('o domínio "{fqdn}" tem {n:d} contatos'))
def _then_54(fqdn: str, n: int, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    domain = run(domains_repo.get_domain_by_fqdn(db_session, fqdn))
    count = 0
    if domain is not None:
        count = run(
            db_session.scalar(
                select(func.count())
                .select_from(ContactRow)
                .where(ContactRow.domain_id == domain.id)
            )
        )
    assert count == n


@then(parsers.parse("o job fica {status}"))
def _then_55(
    status: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    run(db_session.flush())
    db_session.expire_all()
    job = run(jobs_repo.get_job(db_session, ctx.job_id))
    assert job is not None
    assert job.status == JobStatus[status]


@then(parsers.parse("o job tem data de término"))
def _then_56(ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    run(db_session.flush())
    db_session.expire_all()
    job = run(jobs_repo.get_job(db_session, ctx.job_id))
    assert job is not None
    assert job.finished_at is not None


@then(parsers.parse("o job não tem data de término"))
def _then_57(ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    run(db_session.flush())
    db_session.expire_all()
    job = run(jobs_repo.get_job(db_session, ctx.job_id))
    assert job is not None
    assert job.finished_at is None


@then(parsers.parse("o job tem {n:d} itens no total"))
def _then_58(n: int, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    run(db_session.flush())
    total = run(
        db_session.scalar(
            select(func.count()).select_from(JobItemRow).where(JobItemRow.job_id == ctx.job_id)
        )
    )
    assert total == n


@then(parsers.parse('o contador "{chave}" do job vale {n:d}'))
def _then_59(
    chave: str, n: int, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    run(db_session.flush())
    db_session.expire_all()
    job = run(jobs_repo.get_job(db_session, ctx.job_id))
    assert job is not None
    assert job.counters.get(chave, 0) == n


@then(parsers.parse('o item {step} da empresa "{nome}" fica {status}'))
def _then_60(
    step: str,
    nome: str,
    status: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    item = find_item(ctx, nome, step, db_session, run)
    assert item is not None
    assert item.status == JobItemStatus[status]


@then(parsers.parse('o item {step} da empresa "{nome}" tem o erro "{codigo}"'))
def _then_61(
    step: str,
    nome: str,
    codigo: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    item = find_item(ctx, nome, step, db_session, run)
    assert item is not None
    assert item.error_code == codigo


@then(parsers.parse('a empresa "{nome}" não tem item {step}'))
def _then_62(
    nome: str, step: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert find_item(ctx, nome, step, db_session, run) is None


@then(parsers.parse("o worker processou {n:d} itens nesta rodada"))
def _then_63(ctx: ScenarioState, n: int) -> None:
    assert ctx.processed == n


@then(parsers.parse('o log contém "{texto}"'))
def _then_64(log_lines: list[str], texto: str) -> None:
    assert any(texto in line for line in log_lines)


@then(parsers.parse('o log não contém "{texto}"'))
def _then_65(log_lines: list[str], texto: str) -> None:
    assert not any(texto in line for line in log_lines)


@then(parsers.parse('a página "{url}" foi buscada {n:d} vezes'))
def _then_66(url: str, n: int, fakes: Fakes) -> None:
    assert fakes.fetcher.calls.count(url) == n
