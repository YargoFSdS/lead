"""Construtores de dados dos cenários da T8 (spec 08 §9; plano T8-04).

Toda função recebe `run` (a fixture da Fase 0) e `sf` (a `session_factory` do teste), abre
`async with sf() as s, s.begin():` e passa pelos repositórios da Fase 0. `now` vem de quem chama.
Valores de contato chegam já normalizados (e-mail em minúsculas, telefone em E.164). Dados são
fictícios: domínios `.example`, CNPJs de `tests/fixtures/cnpj.py`, telefones `+55 21`.

SQL direto de teste (`insert`/`update`) só onde o repositório recusaria ou não produz o estado
pedido pelo cenário; cada caso está marcado no docstring da função.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Protocol, TypeVar
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.hashing import sha256_hex, value_hash
from app.core.normalize import cnpj_is_head, is_free_email_domain
from app.domain.constants import PROVIDER_LOCAL
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    EmailCheckStatus,
    EmailDomainKind,
    EvidenceKind,
    EvidenceSourceType,
    ImportKind,
    ImportStatus,
    JobItemStatus,
    JobStatus,
    PhoneCheckStatus,
    PhoneLineType,
    RegistryStatus,
    SharedReason,
    Step,
    SuppressionReason,
)
from app.domain.models import JobOptions
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import evidence as evidence_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories import provider_usage as usage_repo
from app.repositories import registry as registry_repo
from app.repositories.evidence import evidence_content_hash
from app.repositories.models import (
    CompanyDomainRow,
    CompanyRow,
    ContactRow,
    EvidenceRow,
    JobItemRow,
    JobRow,
    SuppressionRow,
)
from app.repositories.types import (
    CompanyUpsert,
    ContactCheckUpsert,
    ContactUpsert,
    EvidenceCreate,
    JobCreate,
    LinkDecision,
    LinkProposal,
    ProviderUsageCreate,
    RegistryRecordUpsert,
)
from tests.fixtures.cnpj import CnpjFactory

T = TypeVar("T")

# Mesmo snapshot de `REGISTRY_SNAPSHOT` em tests/acceptance/conftest.py.
_REGISTRY_SNAPSHOT = "2026-11"
# Tamanho de bloco da carga em massa (`BULK_MAX_ROWS` dos repositórios).
_BULK_BLOCK = 1000


class Run(Protocol):
    """O `run` da fixture: executa um aguardável no laço dos testes síncronos."""

    def __call__(self, aw: Awaitable[T]) -> T: ...


def _contact_type(valor: str) -> ContactType:
    return ContactType.EMAIL if "@" in valor else ContactType.PHONE


def _chunks[R](rows: Sequence[R], size: int) -> list[Sequence[R]]:
    return [rows[i : i + size] for i in range(0, len(rows), size)]


def new_import(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    kind: ImportKind = ImportKind.COMPANIES,
    status: ImportStatus = ImportStatus.COMPLETED,
) -> UUID:
    """Cria uma importação com SHA-256 aleatório e a fecha com `status`."""
    return run(_new_import(sf, now=now, kind=kind, status=status))


async def _new_import(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    kind: ImportKind,
    status: ImportStatus,
) -> UUID:
    async with sf() as s, s.begin():
        import_id, _ = await imports_repo.create_import(
            s,
            kind=kind,
            filename="importacao-teste.csv",
            sha256=sha256_hex(uuid.uuid4().hex),
            now=now,
        )
        await imports_repo.finish_import(
            s,
            import_id,
            status=status,
            row_count=0,
            accepted_count=0,
            rejected_count=0,
            rejected_report=[],
        )
    return import_id


def new_company(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    name: str,
    cnpj: str,
    import_id: UUID,
    eligibility: Eligibility = Eligibility.ELIGIBLE,
    trade_name: str | None = None,
    city: str | None = None,
    state: str | None = None,
) -> CompanyRow:
    """Cria (ou atualiza, pelo CNPJ) a empresa e fixa a elegibilidade.

    `campos` da spec viraram os três parâmetros nomeados (`trade_name`, `city`, `state`), que
    são os únicos campos de `CompanyUpsert` além do nome e do CNPJ.
    """
    return run(
        _new_company(
            sf,
            now=now,
            name=name,
            cnpj=cnpj,
            import_id=import_id,
            eligibility=eligibility,
            trade_name=trade_name,
            city=city,
            state=state,
        )
    )


async def _new_company(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    name: str,
    cnpj: str,
    import_id: UUID,
    eligibility: Eligibility,
    trade_name: str | None,
    city: str | None,
    state: str | None,
) -> CompanyRow:
    async with sf() as s, s.begin():
        company_id, _ = await companies_repo.upsert_company(
            s,
            CompanyUpsert(
                cnpj=cnpj,
                import_id=import_id,
                legal_name=name,
                trade_name=trade_name,
                city=city,
                state=state,
            ),
            now=now,
        )
        await companies_repo.set_eligibility(s, company_id, eligibility, now=now)
        row = await companies_repo.get_company(s, company_id)
    if row is None:
        raise LookupError("empresa recém-gravada não encontrada")
    return row


def new_link(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    company_id: UUID,
    fqdn: str,
    status: DomainLinkStatus,
    source: DomainSource,
    inherited: bool = False,
    decided_by: DecidedBy = DecidedBy.RULE,
) -> CompanyDomainRow:
    """Cria o vínculo empresa-domínio e aplica a decisão de `status` (se não for CANDIDATE).

    O `kind` é `EMAIL` quando a origem termina em `_EMAIL`, senão `WEBSITE`. Se `decide_link`
    recusar (domínio compartilhado), grava o status por SQL de teste: o cenário de defesa em
    profundidade precisa de um estado que o repositório não produz.
    """
    return run(
        _new_link(
            sf,
            now=now,
            company_id=company_id,
            fqdn=fqdn,
            status=status,
            source=source,
            inherited=inherited,
            decided_by=decided_by,
        )
    )


async def _new_link(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    company_id: UUID,
    fqdn: str,
    status: DomainLinkStatus,
    source: DomainSource,
    inherited: bool,
    decided_by: DecidedBy,
) -> CompanyDomainRow:
    kind = DomainLinkKind.EMAIL if source.value.endswith("_EMAIL") else DomainLinkKind.WEBSITE
    async with sf() as s, s.begin():
        domain = await domains_repo.get_or_create_domain(s, fqdn)
        await links_repo.propose_link(
            s,
            LinkProposal(company_id=company_id, domain_id=domain.id, kind=kind, source=source),
            now=now,
        )
        if status != DomainLinkStatus.CANDIDATE:
            applied = await links_repo.decide_link(
                s,
                LinkDecision(
                    company_id=company_id,
                    domain_id=domain.id,
                    kind=kind,
                    source=source,
                    status=status,
                    decided_by=decided_by,
                    inherited=inherited,
                ),
                now=now,
            )
            if not applied:  # SQL de teste: estado que decide_link não produz (ver docstring)
                await s.execute(
                    update(CompanyDomainRow)
                    .where(
                        CompanyDomainRow.company_id == company_id,
                        CompanyDomainRow.domain_id == domain.id,
                        CompanyDomainRow.kind == kind,
                    )
                    .values(status=status, decided_by=decided_by, inherited=inherited)
                )
        await links_repo.recompute_company_domain_state(s, company_id, now=now)
        link = await links_repo.get_link(s, company_id, domain.id, kind)
    if link is None:
        raise LookupError("vínculo recém-gravado não encontrado")
    return link


def mark_shared(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    fqdn: str,
) -> None:
    """Marca o domínio como compartilhado (motivo `MANUAL`), criando-o se faltar."""
    run(_mark_shared(sf, now=now, fqdn=fqdn))


async def _mark_shared(sf: async_sessionmaker[AsyncSession], *, now: datetime, fqdn: str) -> None:
    async with sf() as s, s.begin():
        domain = await domains_repo.get_or_create_domain(s, fqdn)
        await domains_repo.mark_shared(s, domain.id, SharedReason.MANUAL, now=now)


def site_contact(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    fqdn: str,
    pepper: bytes,
    with_evidence: bool = True,
    looks_personal: bool = False,
    deobfuscated: bool = False,
    department: Department = Department.UNKNOWN,
    confidence: float | None = None,
) -> tuple[UUID | None, UUID | None]:
    """Contato publicado no site do domínio, com evidência `CONTACT_PUBLISHED` por padrão.

    Devolve `(contact_id, evidence_id)`; `contact_id` é `None` se o valor está suprimido.
    """
    return run(
        _site_contact(
            sf,
            now=now,
            valor=valor,
            fqdn=fqdn,
            pepper=pepper,
            with_evidence=with_evidence,
            looks_personal=looks_personal,
            deobfuscated=deobfuscated,
            department=department,
            confidence=confidence,
        )
    )


async def _site_contact(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    fqdn: str,
    pepper: bytes,
    with_evidence: bool,
    looks_personal: bool,
    deobfuscated: bool,
    department: Department,
    confidence: float | None,
) -> tuple[UUID | None, UUID | None]:
    async with sf() as s, s.begin():
        domain = await domains_repo.get_or_create_domain(s, fqdn)
        evidence_id: UUID | None = None
        if with_evidence:
            evidence_id = await evidence_repo.add_evidence(
                s,
                EvidenceCreate(
                    domain_id=domain.id,
                    company_id=None,
                    source_type=EvidenceSourceType.PAGE_TEXT,
                    kind=EvidenceKind.CONTACT_PUBLISHED,
                    source_url=f"https://{domain.fqdn}/contato",
                    excerpt=f"Contato: {valor}",
                    captured_at=now,
                ),
                now=now,
            )
        contact_id = await contacts_repo.upsert_contact(
            s,
            ContactUpsert(
                type=_contact_type(valor),
                normalized_value=valor,
                origin=ContactOrigin.SITE,
                domain_id=domain.id,
                department=department,
                department_confidence=confidence,
                evidence_id=evidence_id,
                looks_personal=looks_personal,
                deobfuscated=deobfuscated,
            ),
            pepper=pepper,
            now=now,
        )
    return contact_id, evidence_id


def company_contact(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    company_id: UUID,
    origin: ContactOrigin,
    pepper: bytes,
) -> UUID | None:
    """Contato da empresa (`IMPORT` ou `REGISTRY`), sem evidência. `None` se suprimido."""
    return run(
        _company_contact(
            sf,
            now=now,
            valor=valor,
            company_id=company_id,
            origin=origin,
            pepper=pepper,
        )
    )


async def _company_contact(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    company_id: UUID,
    origin: ContactOrigin,
    pepper: bytes,
) -> UUID | None:
    async with sf() as s, s.begin():
        return await contacts_repo.upsert_contact(
            s,
            ContactUpsert(
                type=_contact_type(valor),
                normalized_value=valor,
                origin=origin,
                company_id=company_id,
            ),
            pepper=pepper,
            now=now,
        )


def raw_site_contact(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    fqdn: str,
    pepper: bytes,
) -> UUID:
    """Contato de site gravado por `insert` direto (SQL de teste).

    É o "inserido diretamente no banco depois da supressão": `upsert_contact` recusaria.
    """
    return run(_raw_site_contact(sf, now=now, valor=valor, fqdn=fqdn, pepper=pepper))


async def _raw_site_contact(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    fqdn: str,
    pepper: bytes,
) -> UUID:
    async with sf() as s, s.begin():
        domain = await domains_repo.get_or_create_domain(s, fqdn)
        contact_id = uuid.uuid4()
        await s.execute(
            insert(ContactRow).values(
                _contact_values(
                    contact_id=contact_id,
                    valor=valor,
                    origin=ContactOrigin.SITE,
                    domain_id=domain.id,
                    company_id=None,
                    pepper=pepper,
                    now=now,
                )
            )
        )
    return contact_id


def _contact_values(
    *,
    contact_id: UUID,
    valor: str,
    origin: ContactOrigin,
    domain_id: UUID | None,
    company_id: UUID | None,
    pepper: bytes,
    now: datetime,
) -> dict[str, object]:
    return {
        "id": contact_id,
        "company_id": company_id,
        "domain_id": domain_id,
        "type": _contact_type(valor),
        "normalized_value": valor,
        "value_hash": value_hash(valor, pepper),
        "department": Department.UNKNOWN,
        "origin": origin,
        "looks_personal": False,
        "deobfuscated": False,
        "evidence_id": None,
        "first_seen_at": now,
        "last_seen_at": now,
    }


def contact_check(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    status: str,
    pepper: bytes,
    line_type: PhoneLineType | None = None,
    expires_at: datetime | None = None,
) -> None:
    """Verificação do contato. `status` é o nome do enum do tipo (e-mail ou telefone).

    E-mail usa `provider="fake"`; telefone, `PROVIDER_LOCAL`.
    """
    run(
        _contact_check(
            sf,
            now=now,
            valor=valor,
            status=status,
            pepper=pepper,
            line_type=line_type,
            expires_at=expires_at,
        )
    )


async def _contact_check(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    valor: str,
    status: str,
    pepper: bytes,
    line_type: PhoneLineType | None,
    expires_at: datetime | None,
) -> None:
    is_email = "@" in valor
    typed_status: EmailCheckStatus | PhoneCheckStatus = (
        EmailCheckStatus(status) if is_email else PhoneCheckStatus(status)
    )
    async with sf() as s, s.begin():
        await contacts_repo.upsert_contact_check(
            s,
            ContactCheckUpsert(
                type=_contact_type(valor),
                normalized_value=valor,
                status=typed_status,
                provider="fake" if is_email else PROVIDER_LOCAL,
                line_type=line_type,
                expires_at=expires_at,
            ),
            pepper=pepper,
            now=now,
        )


def set_evidence(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    evidence_id: UUID,
    source_url: str | None = None,
    excerpt: str | None = None,
    captured_at: datetime | None = None,
) -> None:
    """Troca campos de uma evidência por SQL de teste e recalcula `content_hash`."""
    run(
        _set_evidence(
            sf,
            evidence_id=evidence_id,
            source_url=source_url,
            excerpt=excerpt,
            captured_at=captured_at,
        )
    )


async def _set_evidence(
    sf: async_sessionmaker[AsyncSession],
    *,
    evidence_id: UUID,
    source_url: str | None,
    excerpt: str | None,
    captured_at: datetime | None,
) -> None:
    async with sf() as s, s.begin():
        row = await s.get(EvidenceRow, evidence_id)
        if row is None:
            raise LookupError("evidência não encontrada")
        url = row.source_url if source_url is None else source_url
        text = row.excerpt if excerpt is None else excerpt
        await s.execute(
            update(EvidenceRow)
            .where(EvidenceRow.id == evidence_id)
            .values(
                source_url=url,
                excerpt=text,
                captured_at=row.captured_at if captured_at is None else captured_at,
                content_hash=evidence_content_hash(row.kind.value, url, text),
            )
        )


def attach(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    link_id: UUID,
    evidence_id: UUID,
) -> None:
    """Liga uma evidência já gravada ao vínculo (`attach_evidence`)."""
    run(_attach(sf, link_id=link_id, evidence_id=evidence_id))


async def _attach(
    sf: async_sessionmaker[AsyncSession], *, link_id: UUID, evidence_id: UUID
) -> None:
    async with sf() as s, s.begin():
        await links_repo.attach_evidence(s, link_id, [evidence_id])


def link_evidence(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    link: CompanyDomainRow,
    source_url: str,
    excerpt: str,
    kind: EvidenceKind = EvidenceKind.NAME_MATCH,
) -> UUID:
    """Grava evidência da empresa e do domínio do vínculo e a liga a ele. Devolve o id."""
    return run(
        _link_evidence(
            sf,
            now=now,
            link=link,
            source_url=source_url,
            excerpt=excerpt,
            kind=kind,
        )
    )


async def _link_evidence(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    link: CompanyDomainRow,
    source_url: str,
    excerpt: str,
    kind: EvidenceKind,
) -> UUID:
    async with sf() as s, s.begin():
        evidence_id = await evidence_repo.add_evidence(
            s,
            EvidenceCreate(
                domain_id=link.domain_id,
                company_id=link.company_id,
                source_type=EvidenceSourceType.PAGE_TEXT,
                kind=kind,
                source_url=source_url,
                excerpt=excerpt,
                captured_at=now,
            ),
            now=now,
        )
        await links_repo.attach_evidence(s, link.id, [evidence_id])
    return evidence_id


def suppress_hash(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    contact_type: ContactType,
    valor: str,
    pepper: bytes,
) -> None:
    """Põe o hash do valor na lista de supressão por `insert` direto (motivo `OPPOSITION`).

    Idempotente: um hash já presente é ignorado.
    """
    run(_suppress_hash(sf, now=now, contact_type=contact_type, valor=valor, pepper=pepper))


async def _suppress_hash(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    contact_type: ContactType,
    valor: str,
    pepper: bytes,
) -> None:
    async with sf() as s, s.begin():
        await s.execute(
            insert(SuppressionRow)
            .values(
                type=contact_type,
                value_hash=value_hash(valor, pepper),
                reason=SuppressionReason.OPPOSITION,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["type", "value_hash"])
        )


def registry_record(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    cnpj: str,
    email_domain: str | None = None,
) -> None:
    """Grava o registro do cadastro (situação ativa, snapshot fixo) com o domínio de e-mail."""
    run(_registry_record(sf, now=now, cnpj=cnpj, email_domain=email_domain))


async def _registry_record(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    cnpj: str,
    email_domain: str | None,
) -> None:
    kind: EmailDomainKind | None = None
    if email_domain is not None:
        kind = (
            EmailDomainKind.FREE_PROVIDER
            if is_free_email_domain(email_domain)
            else EmailDomainKind.CORPORATE
        )
    record = RegistryRecordUpsert(
        cnpj=cnpj,
        status=RegistryStatus.ACTIVE,
        status_date=None,
        is_head=cnpj_is_head(cnpj),
        legal_nature_code=None,
        cnae_main=None,
        email_domain=email_domain,
        email_domain_kind=kind,
        snapshot=_REGISTRY_SNAPSHOT,
    )
    async with sf() as s, s.begin():
        await registry_repo.bulk_upsert_registry_records(s, [record], now=now)


def new_job(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    import_id: UUID,
    status: JobStatus,
    budget: str,
    reserved: str = "0",
    spent: str = "0",
) -> UUID:
    """Cria o job, leva-o a `status` e fixa `reserved_usd` e `spent_usd` (SQL de teste)."""
    return run(
        _new_job(
            sf,
            now=now,
            import_id=import_id,
            status=status,
            budget=budget,
            reserved=reserved,
            spent=spent,
        )
    )


async def _new_job(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    import_id: UUID,
    status: JobStatus,
    budget: str,
    reserved: str,
    spent: str,
) -> UUID:
    async with sf() as s, s.begin():
        job_id, _ = await jobs_repo.create_job(
            s,
            JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal(budget)),
            now=now,
        )
        await jobs_repo.set_job_status(s, job_id, status, now=now)
        await s.execute(
            update(JobRow)
            .where(JobRow.id == job_id)
            .values(reserved_usd=Decimal(reserved), spent_usd=Decimal(spent))
        )
    return job_id


def job_items(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    job_id: UUID,
    company_ids: Sequence[UUID],
    step: Step,
    status: JobItemStatus,
) -> None:
    """Enfileira um item por empresa na etapa e fixa o status deles (SQL de teste)."""
    run(
        _job_items(
            sf,
            now=now,
            job_id=job_id,
            company_ids=company_ids,
            step=step,
            status=status,
        )
    )


async def _job_items(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    job_id: UUID,
    company_ids: Sequence[UUID],
    step: Step,
    status: JobItemStatus,
) -> None:
    async with sf() as s, s.begin():
        await items_repo.enqueue_items(s, job_id, company_ids, step, now=now)
        await s.execute(
            update(JobItemRow)
            .where(
                JobItemRow.job_id == job_id,
                JobItemRow.step == step,
                JobItemRow.company_id.in_(list(company_ids)),
            )
            .values(status=status, updated_at=now)
        )


def usage(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    job_id: UUID | None,
    provider: str,
    operation: str,
    units: int,
    estimated: str,
    actual: str,
) -> UUID:
    """Registra uso de provedor e liquida com o custo real. Devolve o id da linha."""
    return run(
        _usage(
            sf,
            now=now,
            job_id=job_id,
            provider=provider,
            operation=operation,
            units=units,
            estimated=estimated,
            actual=actual,
        )
    )


async def _usage(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    job_id: UUID | None,
    provider: str,
    operation: str,
    units: int,
    estimated: str,
    actual: str,
) -> UUID:
    async with sf() as s, s.begin():
        usage_id = await usage_repo.record_usage(
            s,
            ProviderUsageCreate(
                job_id=job_id,
                provider=provider,
                operation=operation,
                units=units,
                estimated_cost_usd=Decimal(estimated),
            ),
            now=now,
        )
        await usage_repo.settle_usage(
            s,
            usage_id,
            units=units,
            actual_cost_usd=Decimal(actual),
            metadata_minimized={},
        )
    return usage_id


def bulk_companies(
    run: Run,
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    n: int,
    contacts_each: int,
    import_id: UUID,
    pepper: bytes,
    cnpj_factory: CnpjFactory,
) -> list[str]:
    """Carga em massa: `n` empresas elegíveis, cada uma com `contacts_each` e-mails `IMPORT`.

    Empresas em blocos de 1.000 (`bulk_upsert_companies`); e-mails `contato<k>@empresa<i>.example`
    com `k` e `i` começando em 1. Devolve os CNPJs na ordem de criação.
    """
    return run(
        _bulk_companies(
            sf,
            now=now,
            n=n,
            contacts_each=contacts_each,
            import_id=import_id,
            pepper=pepper,
            cnpj_factory=cnpj_factory,
        )
    )


async def _bulk_companies(
    sf: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
    n: int,
    contacts_each: int,
    import_id: UUID,
    pepper: bytes,
    cnpj_factory: CnpjFactory,
) -> list[str]:
    cnpjs = [cnpj_factory.numeric() for _ in range(n)]
    async with sf() as s, s.begin():
        for start in range(0, n, _BULK_BLOCK):
            block = cnpjs[start : start + _BULK_BLOCK]
            await companies_repo.bulk_upsert_companies(
                s,
                [CompanyUpsert(cnpj=cnpj, import_id=import_id) for cnpj in block],
                now=now,
            )
            await s.execute(
                update(CompanyRow)
                .where(CompanyRow.cnpj.in_(block))
                .values(eligibility=Eligibility.ELIGIBLE, updated_at=now)
            )
            found = await s.execute(
                select(CompanyRow.cnpj, CompanyRow.id).where(CompanyRow.cnpj.in_(block))
            )
            ids = dict(found.all())
            rows = [
                _contact_values(
                    contact_id=uuid.uuid4(),
                    valor=f"contato{k}@empresa{start + offset + 1}.example",
                    origin=ContactOrigin.IMPORT,
                    domain_id=None,
                    company_id=ids[cnpj],
                    pepper=pepper,
                    now=now,
                )
                for offset, cnpj in enumerate(block)
                for k in range(1, contacts_each + 1)
            ]
            for chunk in _chunks(rows, _BULK_BLOCK):
                await s.execute(insert(ContactRow).values(list(chunk)))
    return cnpjs
