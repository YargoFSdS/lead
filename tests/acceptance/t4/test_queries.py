"""Leituras próprias da etapa CONTACTS (spec 04 §3 `queries.py`, R30, R33, R34; plano T4-37).

Testes `[db]` com `run`, `db_session` e `make_company`. Os domínios, vínculos e contatos são
criados direto pelos modelos ORM (só para preparar o banco de teste).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    SharedReason,
)
from app.repositories.models import CompanyDomainRow, CompanyRow, ContactRow, DomainRow
from app.services.crawling.queries import (
    DomainTarget,
    Eligible,
    eligible_domains,
    get_crawled_at,
    site_contact_keys,
)
from tests.conftest import TEST_NOW

LIMIT = 3


def _domain(
    db_session: AsyncSession,
    run: Callable[..., Any],
    fqdn: str,
    *,
    is_shared: bool = False,
    crawled_at: datetime | None = None,
) -> DomainRow:
    row = DomainRow(
        id=uuid.uuid4(),
        fqdn=fqdn,
        registrable_domain=fqdn,
        is_shared=is_shared,
        shared_reason=SharedReason.MANUAL if is_shared else None,
        crawled_at=crawled_at,
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _link(
    db_session: AsyncSession,
    run: Callable[..., Any],
    company: CompanyRow,
    domain: DomainRow,
    *,
    status: DomainLinkStatus = DomainLinkStatus.CONFIRMED,
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
) -> None:
    decided_by = None if status is DomainLinkStatus.CANDIDATE else DecidedBy.HUMAN
    db_session.add(
        CompanyDomainRow(
            id=uuid.uuid4(),
            company_id=company.id,
            domain_id=domain.id,
            kind=kind,
            status=status,
            source=DomainSource.INFORMED,
            decided_by=decided_by,
            inherited=False,
            created_at=TEST_NOW,
            updated_at=TEST_NOW,
        )
    )
    run(db_session.flush())


def _contact(
    db_session: AsyncSession,
    run: Callable[..., Any],
    value: str,
    *,
    contact_type: ContactType,
    origin: ContactOrigin,
    company: CompanyRow | None = None,
    domain: DomainRow | None = None,
) -> None:
    db_session.add(
        ContactRow(
            id=uuid.uuid4(),
            company_id=company.id if company is not None else None,
            domain_id=domain.id if domain is not None else None,
            type=contact_type,
            normalized_value=value,
            value_hash=hashlib.sha256(value.encode()).hexdigest(),
            origin=origin,
            first_seen_at=TEST_NOW,
            last_seen_at=TEST_NOW,
        )
    )
    run(db_session.flush())


def test_empresa_sem_vinculo_nao_tem_alvo(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company()
    assert run(eligible_domains(db_session, company.id, limit=LIMIT)) == Eligible(0, ())


def test_vinculos_que_nao_sao_confirmados_nao_contam(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company()
    for status in (
        DomainLinkStatus.CANDIDATE,
        DomainLinkStatus.REVIEW_REQUIRED,
        DomainLinkStatus.REJECTED,
    ):
        domain = _domain(db_session, run, f"{status.value.lower()}.example")
        _link(db_session, run, company, domain, status=status)
    assert run(eligible_domains(db_session, company.id, limit=LIMIT)) == Eligible(0, ())


def test_confirmado_compartilhado_conta_mas_nao_vira_alvo(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company()
    shared = _domain(db_session, run, "compartilhado.example", is_shared=True)
    _link(db_session, run, company, shared)
    assert run(eligible_domains(db_session, company.id, limit=LIMIT)) == Eligible(1, ())


def test_quatro_confirmados_geram_tres_alvos_ordenados_por_fqdn(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company()
    for fqdn in ("d.example", "b.example", "a.example", "c.example"):
        _link(db_session, run, company, _domain(db_session, run, fqdn))
    result = run(eligible_domains(db_session, company.id, limit=LIMIT))
    assert result.confirmed == 4
    assert [t.fqdn for t in result.targets] == ["a.example", "b.example", "c.example"]
    assert all(isinstance(t, DomainTarget) for t in result.targets)


def test_vinculos_website_e_email_no_mesmo_dominio_viram_um_alvo(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company()
    domain = _domain(db_session, run, "unico.example")
    _link(db_session, run, company, domain, kind=DomainLinkKind.WEBSITE)
    _link(db_session, run, company, domain, kind=DomainLinkKind.EMAIL)
    result = run(eligible_domains(db_session, company.id, limit=LIMIT))
    assert result.confirmed == 1
    assert [t.fqdn for t in result.targets] == ["unico.example"]


def test_get_crawled_at_nulo_e_preenchido(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    nunca = _domain(db_session, run, "nunca.example")
    assert run(get_crawled_at(db_session, nunca.id)) is None
    marcado = _domain(db_session, run, "marcado.example", crawled_at=TEST_NOW)
    assert run(get_crawled_at(db_session, marcado.id)) == TEST_NOW


def test_site_contact_keys_so_traz_contatos_site_do_dominio(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company()
    domain = _domain(db_session, run, "site.example")
    outro = _domain(db_session, run, "outro.example")
    _contact(
        db_session,
        run,
        "contato@site.example",
        contact_type=ContactType.EMAIL,
        origin=ContactOrigin.SITE,
        domain=domain,
    )
    _contact(
        db_session,
        run,
        "+5521999990000",
        contact_type=ContactType.PHONE,
        origin=ContactOrigin.SITE,
        domain=domain,
    )
    _contact(
        db_session,
        run,
        "outro@site.example",
        contact_type=ContactType.EMAIL,
        origin=ContactOrigin.SITE,
        domain=outro,
    )
    # IMPORT da empresa com o mesmo valor do SITE: fica de fora
    _contact(
        db_session,
        run,
        "contato@site.example",
        contact_type=ContactType.EMAIL,
        origin=ContactOrigin.IMPORT,
        company=company,
    )
    assert run(site_contact_keys(db_session, domain.id)) == {
        (ContactType.EMAIL, "contato@site.example"),
        (ContactType.PHONE, "+5521999990000"),
    }
