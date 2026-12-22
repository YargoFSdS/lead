"""Preparação e execução de etapa para os steps da T6 (spec 06, §7; P3, P4, P14).

Funções sem decorador, chamadas pelos steps de `conftest.py` e dos arquivos de teste. O pepper é
sempre `deps.settings.pepper` (convenção 9 do plano); nunca `TEST_PEPPER`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.hashing import value_hash
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    ImportKind,
    JobStatus,
    Step,
)
from app.domain.models import JobOptions, StepContext
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import CompanyRow, ContactCheckRow
from app.repositories.types import (
    ContactCheckUpsert,
    ContactUpsert,
    JobCreate,
    LinkDecision,
    LinkProposal,
)

Run = Callable[..., Any]


def cadastra_empresa(
    ctx: Any,
    nome: str,
    make_company: Callable[..., CompanyRow],
    session: AsyncSession,
    run: Run,
    now: datetime,
) -> Any:
    """Empresa ativa no cadastro (elegibilidade ELIGIBLE), registrada em `ctx.companies`."""
    row = make_company(name=nome)
    run(companies_repo.set_eligibility(session, row.id, Eligibility.ELIGIBLE, now=now))
    ctx.companies[nome] = row.id
    ctx.cnpjs[nome] = row.cnpj
    return row.id


def empresa_da_vez(ctx: Any) -> Any:
    """Id da empresa de `ctx.extra["empresa"]` (definida pelo primeiro `Dado` do cenário)."""
    return ctx.companies[ctx.extra["empresa"]]


def cria_job(
    ctx: Any,
    session: AsyncSession,
    run: Run,
    now: datetime,
    *,
    options: JobOptions,
    budget: str = "10.000000",
) -> None:
    """Job do cenário em `QUEUED`; a importação dele é criada uma vez por cenário."""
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
    data = JobCreate(import_id=ctx.import_id, options=options, budget_usd=Decimal(budget))
    ctx.job_id, _ = run(jobs_repo.create_job(session, data, now=now))


def gravar_contato(deps: Deps, session: AsyncSession, run: Run, data: ContactUpsert) -> Any:
    """`upsert_contact` com o pepper de `Settings` e o relógio do teste; `None` se suprimido."""
    return run(
        contacts_repo.upsert_contact(
            session, data, pepper=deps.settings.pepper, now=deps.clock.now()
        )
    )


def gravar_verificacao(
    deps: Deps, session: AsyncSession, run: Run, data: ContactCheckUpsert, now: datetime
) -> bool:
    """`upsert_contact_check`; `False` se o valor está suprimido (R16)."""
    return bool(
        run(contacts_repo.upsert_contact_check(session, data, pepper=deps.settings.pepper, now=now))
    )


def ler_verificacao(
    deps: Deps, session: AsyncSession, run: Run, tipo: ContactType, valor: str
) -> ContactCheckRow | None:
    """Linha de `contact_checks` do valor, relida do banco (depois de `flush` e `expire_all`)."""
    run(session.flush())
    session.expire_all()
    chave = (tipo, value_hash(valor, deps.settings.pepper))
    return run(contacts_repo.get_contact_checks(session, [chave])).get(chave)


def publica_contato_no_site(
    deps: Deps,
    session: AsyncSession,
    run: Run,
    valor: str,
    fqdn: str,
    *,
    looks_personal: bool = False,
    deobfuscated: bool = False,
) -> None:
    """Contato `SITE` do domínio, sem evidência (P14)."""
    dominio = run(domains_repo.get_or_create_domain(session, fqdn))
    gravar_contato(
        deps,
        session,
        run,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=ContactOrigin.SITE,
            domain_id=dominio.id,
            looks_personal=looks_personal,
            deobfuscated=deobfuscated,
        ),
    )


def confirma_dominio(
    deps: Deps, session: AsyncSession, run: Run, company_id: Any, fqdn: str
) -> None:
    """Vínculo `WEBSITE` confirmado por regra e recálculo do estado (como `_given_10`)."""
    now = deps.clock.now()
    dominio = run(domains_repo.get_or_create_domain(session, fqdn))
    run(
        links_repo.propose_link(
            session,
            LinkProposal(
                company_id=company_id,
                domain_id=dominio.id,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.INFORMED,
            ),
            now=now,
        )
    )
    aplicada = run(
        links_repo.decide_link(
            session,
            LinkDecision(
                company_id=company_id,
                domain_id=dominio.id,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.HEURISTIC,
                status=DomainLinkStatus.CONFIRMED,
                decided_by=DecidedBy.RULE,
            ),
            now=now,
        )
    )
    assert aplicada, "preparação inválida: decisão de vínculo recusada"
    run(links_repo.recompute_company_domain_state(session, company_id, now=now))


def roda_etapa(
    step: Step,
    nome: str,
    ctx: Any,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    session: AsyncSession,
    run: Run,
) -> None:
    """Mesma sequência de `_when_38`: job para RUNNING, item reservado, handler chamado.

    `AppError` vai para `ctx.error`; resultado para `ctx.result`; qualquer outra exceção propaga
    (é assim que o `NotImplementedError` do esqueleto aparece como vermelho pelo motivo certo).
    """
    now = deps.clock.now()
    if ctx.job_id is None:
        cria_job(ctx, session, run, now, options=JobOptions())
    run(
        jobs_repo.set_job_status(
            session, ctx.job_id, JobStatus.RUNNING, now=now, expected={JobStatus.QUEUED}
        )
    )
    company_id = ctx.companies[nome]
    run(items_repo.enqueue_items(session, ctx.job_id, [company_id], step, now=now))
    claimed = run(items_repo.claim_items(session, now=now, limit=1, job_id=ctx.job_id))
    assert [(c.company_id, c.step) for c in claimed] == [(company_id, step)], (
        "preparação inválida: o item da etapa não foi reservado"
    )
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
        ctx.result = run(handlers[step].handle(context))
    except AppError as error:
        ctx.error = error
