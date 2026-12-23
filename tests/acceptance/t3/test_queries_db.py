"""Leituras próprias da T3 (spec 03 §6.1 R1, R2, R4, R7; plano T3-23; testes `[db]`).

Testes com `run`, `db_session`, `make_company` e `cnpj_factory`. Domínios, vínculos, contatos e
registros são criados direto pelos modelos ORM (só para preparar o banco de teste).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailDomainKind,
    EvidenceKind,
    EvidenceSourceType,
    ImportKind,
    JobItemStatus,
    RegistryStatus,
    SharedReason,
    Step,
)
from app.domain.models import JobOptions
from app.repositories import imports as imports_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    CompanyRow,
    ContactRow,
    DomainRow,
    EvidenceRow,
    JobItemRow,
    RegistryRecordRow,
)
from app.repositories.types import JobCreate
from app.services.domain_discovery import queries
from app.services.domain_discovery.constants import (
    RULE_VERSION,
    RULE_VERSION_SINCE,
    STRONG_SOURCES,
)
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory

SINCE = TEST_NOW
LATER = TEST_NOW + timedelta(hours=1)
EARLIER = TEST_NOW - timedelta(hours=1)

CompanyMaker = Callable[..., CompanyRow]
Run = Callable[..., Any]


def _domain(db_session: AsyncSession, run: Run, fqdn: str, *, is_shared: bool = False) -> DomainRow:
    row = DomainRow(
        id=uuid.uuid4(),
        fqdn=fqdn,
        registrable_domain=fqdn,
        is_shared=is_shared,
        shared_reason=SharedReason.MANUAL if is_shared else None,
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _link(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    domain: DomainRow,
    *,
    status: DomainLinkStatus = DomainLinkStatus.CONFIRMED,
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
    source: DomainSource = DomainSource.INFORMED,
    created_at: datetime = TEST_NOW,
    reasons: list[str] | None = None,
) -> CompanyDomainRow:
    decided_by = None if status is DomainLinkStatus.CANDIDATE else DecidedBy.RULE
    row = CompanyDomainRow(
        id=uuid.uuid4(),
        company_id=company.id,
        domain_id=domain.id,
        kind=kind,
        status=status,
        source=source,
        decided_by=decided_by,
        inherited=False,
        reasons=reasons or [],
        created_at=created_at,
        updated_at=created_at,
        rule_version=RULE_VERSION if decided_by is not None else None,
        checked_at=created_at if decided_by is not None else None,
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _contact(
    db_session: AsyncSession,
    run: Run,
    value: str,
    *,
    contact_type: ContactType = ContactType.EMAIL,
    origin: ContactOrigin = ContactOrigin.REGISTRY,
    company: CompanyRow,
    first_seen_at: datetime = TEST_NOW,
) -> None:
    db_session.add(
        ContactRow(
            id=uuid.uuid4(),
            company_id=company.id,
            type=contact_type,
            normalized_value=value,
            value_hash=hashlib.sha256(value.encode()).hexdigest(),
            origin=origin,
            first_seen_at=first_seen_at,
            last_seen_at=first_seen_at,
        )
    )
    run(db_session.flush())


def _registry(
    db_session: AsyncSession,
    run: Run,
    cnpj: str,
    *,
    email_domain: str | None,
    email_domain_kind: EmailDomainKind | None,
    root_count: int | None,
) -> None:
    db_session.add(
        RegistryRecordRow(
            cnpj=cnpj,
            status=RegistryStatus.ACTIVE,
            is_head=True,
            email_domain=email_domain,
            email_domain_kind=email_domain_kind,
            email_domain_root_count=root_count,
            snapshot="2026-12",
            loaded_at=TEST_NOW,
        )
    )
    run(db_session.flush())


# --- registry_contact_email_domains -------------------------------------------------------


def test_contato_registry_de_email_vira_dominio(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    _contact(db_session, run, "contato@exemplo-lista.example", company=company)

    domains = run(queries.registry_contact_email_domains(db_session, company.id))

    assert domains == ["exemplo-lista.example"]
    assert all("@" not in d for d in domains)


def test_contato_import_telefone_e_de_outra_empresa_ficam_de_fora(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    other = make_company(cnpj=cnpj_factory.numeric())
    _contact(
        db_session,
        run,
        "importado@importado.example",
        origin=ContactOrigin.IMPORT,
        company=company,
    )
    _contact(
        db_session,
        run,
        "21999990000",
        contact_type=ContactType.PHONE,
        company=company,
    )
    _contact(db_session, run, "outra@outra-empresa.example", company=other)

    assert run(queries.registry_contact_email_domains(db_session, company.id)) == []


def test_dois_emails_no_mesmo_dominio_viram_um(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    _contact(db_session, run, "a@exemplo-lista.example", company=company)
    _contact(db_session, run, "b@exemplo-lista.example", company=company)

    domains = run(queries.registry_contact_email_domains(db_session, company.id))

    assert domains == ["exemplo-lista.example"]


# --- known_links ----------------------------------------------------------------------------


@pytest.mark.parametrize("status", list(DomainLinkStatus))
def test_known_links_traz_origens_fortes_em_qualquer_estado(
    db_session: AsyncSession,
    run: Run,
    make_company: CompanyMaker,
    cnpj_factory: CnpjFactory,
    status: DomainLinkStatus,
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    for index, source in enumerate(sorted(STRONG_SOURCES)):
        domain = _domain(db_session, run, f"forte{index}.example")
        _link(db_session, run, company, domain, status=status, source=source)

    links = run(queries.known_links(db_session, company.id))

    assert {link.source for link in links} == set(STRONG_SOURCES)
    assert all(link.status is status for link in links)


def test_known_links_nao_traz_heuristica(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "heuristico.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        source=DomainSource.HEURISTIC,
    )

    assert run(queries.known_links(db_session, company.id)) == []


# --- link_view ------------------------------------------------------------------------------


def test_link_view_de_dominio_inexistente_e_none(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())

    view = run(
        queries.link_view(db_session, company.id, "nao-existe.example", DomainLinkKind.WEBSITE)
    )

    assert view is None


def test_link_view_devolve_os_campos_do_vinculo(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "exemplo-view.example", is_shared=True)
    _link(db_session, run, company, domain, reasons=["CNPJ_EXACT"])

    view = run(queries.link_view(db_session, company.id, domain.fqdn, DomainLinkKind.WEBSITE))

    assert view is not None
    assert view.fqdn == "exemplo-view.example"
    assert view.status is DomainLinkStatus.CONFIRMED
    assert view.reasons == ("CNPJ_EXACT",)
    assert view.domain_is_shared is True


# --- has_new_signal (R1, D3-6) --------------------------------------------------------------


@pytest.mark.parametrize("source", [DomainSource.INFORMED, DomainSource.IMPORT_EMAIL])
def test_candidato_informado_depois_de_since_e_sinal_novo(
    db_session: AsyncSession,
    run: Run,
    make_company: CompanyMaker,
    cnpj_factory: CnpjFactory,
    source: DomainSource,
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "novo-site.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        source=source,
        created_at=LATER,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


def test_candidato_informado_antes_de_since_nao_e_sinal_novo(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "antigo-site.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        source=DomainSource.INFORMED,
        created_at=EARLIER,
    )
    # Já reavaliada com a regra atual (R1 iii): só a regra (i) está em teste aqui.
    _job_item(
        db_session,
        run,
        company,
        step=Step.DOMAIN_FREE,
        status=JobItemStatus.DONE,
        updated_at=_DEPOIS_DA_REGRA,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is False


def test_candidato_heuristico_depois_de_since_nao_e_sinal_novo(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "heuristico-novo.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        source=DomainSource.HEURISTIC,
        created_at=LATER,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is False


def test_contato_registry_de_email_depois_de_since_e_sinal_novo(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    _contact(
        db_session,
        run,
        "novo@exemplo-lista.example",
        company=company,
        first_seen_at=LATER,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


def _job_item(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    *,
    step: Step,
    status: JobItemStatus,
    updated_at: datetime,
) -> None:
    """Item de job da empresa, num job próprio (só para preparar o banco)."""
    import_id, _ = run(
        imports_repo.create_import(
            db_session,
            kind=ImportKind.COMPANIES,
            filename="sinal.csv",
            sha256=uuid.uuid4().hex * 2,
            now=TEST_NOW,
        )
    )
    job_id, _ = run(
        jobs_repo.create_job(
            db_session,
            JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("1")),
            now=TEST_NOW,
        )
    )
    db_session.add(
        JobItemRow(
            id=uuid.uuid4(),
            job_id=job_id,
            company_id=company.id,
            step=step,
            status=status,
            priority=0,
            created_at=updated_at,
            updated_at=updated_at,
        )
    )
    run(db_session.flush())


# --- has_new_signal, regra nova (R1 iii, decisão de 2026-12-23) ------------------------------

_ANTES_DA_REGRA = RULE_VERSION_SINCE - timedelta(hours=1)
_DEPOIS_DA_REGRA = RULE_VERSION_SINCE + timedelta(hours=1)


def test_registry_email_antigo_sem_job_item_e_sinal_novo(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "regra-nova.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        kind=DomainLinkKind.EMAIL,
        source=DomainSource.REGISTRY_EMAIL,
        created_at=EARLIER,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


@pytest.mark.parametrize("status", [JobItemStatus.DONE, JobItemStatus.FAILED])
def test_etapa_concluida_com_regra_atual_tira_o_sinal(
    db_session: AsyncSession,
    run: Run,
    make_company: CompanyMaker,
    cnpj_factory: CnpjFactory,
    status: JobItemStatus,
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "ja-reavaliado.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        kind=DomainLinkKind.EMAIL,
        source=DomainSource.REGISTRY_EMAIL,
        created_at=EARLIER,
    )
    _job_item(
        db_session,
        run,
        company,
        step=Step.DOMAIN_FREE,
        status=status,
        updated_at=_DEPOIS_DA_REGRA,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is False


def test_etapa_concluida_antes_da_regra_atual_nao_tira_o_sinal(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "reavaliado-antes.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        kind=DomainLinkKind.EMAIL,
        source=DomainSource.REGISTRY_EMAIL,
        created_at=EARLIER,
    )
    _job_item(
        db_session,
        run,
        company,
        step=Step.DOMAIN_FREE,
        status=JobItemStatus.DONE,
        updated_at=_ANTES_DA_REGRA,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


@pytest.mark.parametrize("status", [JobItemStatus.RUNNING, JobItemStatus.SKIPPED])
def test_etapa_nao_concluida_depois_da_regra_nao_tira_o_sinal(
    db_session: AsyncSession,
    run: Run,
    make_company: CompanyMaker,
    cnpj_factory: CnpjFactory,
    status: JobItemStatus,
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "nao-concluido.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        kind=DomainLinkKind.EMAIL,
        source=DomainSource.REGISTRY_EMAIL,
        created_at=EARLIER,
    )
    _job_item(
        db_session,
        run,
        company,
        step=Step.DOMAIN_FREE,
        status=status,
        updated_at=_DEPOIS_DA_REGRA,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


def test_etapa_de_outro_passo_nao_tira_o_sinal(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "outro-passo.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        kind=DomainLinkKind.EMAIL,
        source=DomainSource.REGISTRY_EMAIL,
        created_at=EARLIER,
    )
    _job_item(
        db_session,
        run,
        company,
        step=Step.DOMAIN_PAID,
        status=JobItemStatus.DONE,
        updated_at=_DEPOIS_DA_REGRA,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


def test_so_vinculo_heuristico_nao_e_sinal_da_regra_nova(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "so-heuristica.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CANDIDATE,
        source=DomainSource.HEURISTIC,
        created_at=EARLIER,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is False


def test_informado_decidido_por_humano_nao_e_sinal_da_regra_nova(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "decidido-humano.example")
    link = _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.CONFIRMED,
        source=DomainSource.INFORMED,
        created_at=EARLIER,
    )
    link.decided_by = DecidedBy.HUMAN
    run(db_session.flush())

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is False


def test_rejeitado_por_regra_e_sinal_da_regra_nova(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "rejeitado-regra.example")
    _link(
        db_session,
        run,
        company,
        domain,
        status=DomainLinkStatus.REJECTED,
        source=DomainSource.INFORMED,
        created_at=EARLIER,
    )

    assert run(queries.has_new_signal(db_session, company.id, since=SINCE)) is True


# --- root_confirmed_links (R4) --------------------------------------------------------------


def test_root_confirmed_links_traz_so_confirmados_da_outra_empresa(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    cnpj_matriz = cnpj_factory.numeric()
    root = cnpj_matriz[:8]
    company = make_company(cnpj=cnpj_matriz)
    filial = make_company(cnpj=cnpj_factory.branch_of(cnpj_matriz))
    outra_raiz = make_company(cnpj=cnpj_factory.numeric())

    confirmado = _domain(db_session, run, "raiz-confirmado.example")
    compartilhado = _domain(db_session, run, "raiz-compartilhado.example", is_shared=True)
    revisao = _domain(db_session, run, "raiz-revisao.example")
    propria = _domain(db_session, run, "raiz-propria.example")
    _link(db_session, run, filial, confirmado)
    _link(db_session, run, filial, compartilhado)
    _link(db_session, run, filial, revisao, status=DomainLinkStatus.REVIEW_REQUIRED)
    _link(db_session, run, company, propria)
    _link(db_session, run, outra_raiz, _domain(db_session, run, "outra-raiz.example"))

    links = run(
        queries.root_confirmed_links(
            db_session, root, exclude_company_id=company.id, now=TEST_NOW, ttl_days=90
        )
    )

    by_fqdn = {link.fqdn: link.domain_is_shared for link in links}
    assert by_fqdn == {"raiz-confirmado.example": False, "raiz-compartilhado.example": True}


# --- link_status_summary --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], (False, False)),
        ([DomainLinkStatus.REJECTED, DomainLinkStatus.CANDIDATE], (False, False)),
        ([DomainLinkStatus.CONFIRMED], (True, False)),
        ([DomainLinkStatus.REVIEW_REQUIRED], (False, True)),
        ([DomainLinkStatus.CONFIRMED, DomainLinkStatus.REVIEW_REQUIRED], (True, True)),
    ],
)
def test_link_status_summary_nas_combinacoes(
    db_session: AsyncSession,
    run: Run,
    make_company: CompanyMaker,
    cnpj_factory: CnpjFactory,
    statuses: list[DomainLinkStatus],
    expected: tuple[bool, bool],
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    for index, status in enumerate(statuses):
        domain = _domain(db_session, run, f"resumo{index}.example")
        _link(db_session, run, company, domain, status=status)

    assert run(queries.link_status_summary(db_session, company.id)) == expected


# --- registry_view --------------------------------------------------------------------------


def test_registry_view_sem_linha_e_none(
    db_session: AsyncSession, run: Run, cnpj_factory: CnpjFactory
) -> None:
    assert run(queries.registry_view(db_session, cnpj_factory.numeric())) is None


def test_registry_view_devolve_dominio_do_email(
    db_session: AsyncSession, run: Run, cnpj_factory: CnpjFactory
) -> None:
    cnpj = cnpj_factory.numeric()
    _registry(
        db_session,
        run,
        cnpj,
        email_domain="exemplo-lista.example",
        email_domain_kind=EmailDomainKind.CORPORATE,
        root_count=3,
    )

    view = run(queries.registry_view(db_session, cnpj))

    assert view is not None
    assert view.email_domain == "exemplo-lista.example"
    assert view.email_domain_kind is EmailDomainKind.CORPORATE
    assert view.email_domain_root_count == 3


# --- helpers das leituras II (busca e matcher) ----------------------------------------------


def _evidence(
    db_session: AsyncSession,
    run: Run,
    domain: DomainRow,
    company: CompanyRow | None,
    *,
    kind: EvidenceKind,
    source_url: str,
    excerpt: str = "CNPJ exemplo",
) -> EvidenceRow:
    unico = f"{kind}\x1f{source_url}\x1f{excerpt}\x1f{uuid.uuid4()}"
    row = EvidenceRow(
        id=uuid.uuid4(),
        domain_id=domain.id,
        company_id=company.id if company is not None else None,
        source_type=EvidenceSourceType.PAGE_TEXT,
        kind=kind,
        source_url=source_url,
        captured_at=TEST_NOW,
        excerpt=excerpt,
        content_hash=hashlib.sha256(unico.encode()).hexdigest(),
    )
    db_session.add(row)
    run(db_session.flush())
    return row


def _attach(
    db_session: AsyncSession, run: Run, link: CompanyDomainRow, evidences: list[EvidenceRow]
) -> None:
    for evidence in evidences:
        db_session.add(CompanyDomainEvidenceRow(company_domain_id=link.id, evidence_id=evidence.id))
    run(db_session.flush())


def _elegivel(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    fqdn: str,
    *,
    is_shared: bool = False,
    status: DomainLinkStatus = DomainLinkStatus.REVIEW_REQUIRED,
    decided_by: DecidedBy = DecidedBy.RULE,
    source: DomainSource = DomainSource.HEURISTIC,
    reasons: tuple[str, ...] = ("NAME_COMPATIBLE", "WEAK_ORIGIN"),
    name_match: bool = True,
    checked_at: datetime = TEST_NOW,
) -> CompanyDomainRow:
    domain = _domain(db_session, run, fqdn, is_shared=is_shared)
    link = _link(
        db_session,
        run,
        company,
        domain,
        status=status,
        source=source,
        reasons=list(reasons),
    )
    link.decided_by = decided_by
    link.checked_at = checked_at
    run(db_session.flush())
    if name_match:
        evidence = _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.NAME_MATCH,
            source_url=f"https://{fqdn}/",
        )
        _attach(db_session, run, link, [evidence])
    return link


# --- shared_among ---------------------------------------------------------------------------


def test_shared_among_devolve_so_os_fqdns_marcados(db_session: AsyncSession, run: Run) -> None:
    _domain(db_session, run, "compartilhado-a.example", is_shared=True)
    _domain(db_session, run, "compartilhado-b.example", is_shared=True)
    _domain(db_session, run, "nao-compartilhado.example")

    marcados = run(
        queries.shared_among(
            db_session,
            [
                "compartilhado-a.example",
                "nao-compartilhado.example",
                "compartilhado-b.example",
                "nao-existe.example",
            ],
        )
    )

    assert marcados == {"compartilhado-a.example", "compartilhado-b.example"}


# --- rejected_fqdns -------------------------------------------------------------------------


def test_rejected_fqdns_traz_so_os_rejeitados_da_empresa(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    outra = make_company(cnpj=cnpj_factory.numeric())
    _link(
        db_session,
        run,
        company,
        _domain(db_session, run, "rejeitado.example"),
        status=DomainLinkStatus.REJECTED,
    )
    _link(db_session, run, company, _domain(db_session, run, "confirmado-rej.example"))
    _link(
        db_session,
        run,
        company,
        _domain(db_session, run, "revisao-rej.example"),
        status=DomainLinkStatus.REVIEW_REQUIRED,
    )
    _link(
        db_session,
        run,
        outra,
        _domain(db_session, run, "rejeitado-outra.example"),
        status=DomainLinkStatus.REJECTED,
    )

    assert run(queries.rejected_fqdns(db_session, company.id)) == {"rejeitado.example"}


# --- matcher_eligible_links (R40) -----------------------------------------------------------


def test_matcher_traz_vinculo_elegivel(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    link = _elegivel(db_session, run, company, "elegivel-base.example")

    elegiveis = run(queries.matcher_eligible_links(db_session, company.id, limit=3))

    assert [view.link_id for view in elegiveis] == [link.id]


@pytest.mark.parametrize(
    ("fqdn", "kwargs"),
    [
        ("nao-revisao.example", {"status": DomainLinkStatus.CONFIRMED}),
        ("decidido-llm.example", {"decided_by": DecidedBy.LLM}),
        ("decidido-humano.example", {"decided_by": DecidedBy.HUMAN}),
        ("origem-forte.example", {"source": DomainSource.INFORMED}),
        ("sem-nome.example", {"reasons": ("WEAK_ORIGIN",)}),
        ("sem-origem-fraca.example", {"reasons": ("NAME_COMPATIBLE",)}),
        (
            "com-dominio-shared.example",
            {"reasons": ("NAME_COMPATIBLE", "WEAK_ORIGIN", "DOMAIN_SHARED")},
        ),
        (
            "muitas-raizes.example",
            {"reasons": ("NAME_COMPATIBLE", "WEAK_ORIGIN", "MANY_CNPJ_ROOTS")},
        ),
        (
            "injecao.example",
            {"reasons": ("NAME_COMPATIBLE", "WEAK_ORIGIN", "PROMPT_INJECTION_SUSPECTED")},
        ),
        ("compartilhado.example", {"is_shared": True}),
        ("sem-match.example", {"name_match": False}),
    ],
)
def test_matcher_descarta_vinculo_que_nao_atende_r40(
    db_session: AsyncSession,
    run: Run,
    make_company: CompanyMaker,
    cnpj_factory: CnpjFactory,
    fqdn: str,
    kwargs: dict[str, Any],
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    _elegivel(db_session, run, company, fqdn, **kwargs)

    assert run(queries.matcher_eligible_links(db_session, company.id, limit=3)) == []


def test_matcher_com_quatro_elegiveis_e_limite_tres_traz_os_mais_recentes(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    for indice in range(4):
        _elegivel(
            db_session,
            run,
            company,
            f"ordem-{indice}.example",
            checked_at=TEST_NOW + timedelta(minutes=indice),
        )

    elegiveis = run(queries.matcher_eligible_links(db_session, company.id, limit=3))

    assert [view.fqdn for view in elegiveis] == [
        "ordem-3.example",
        "ordem-2.example",
        "ordem-1.example",
    ]


# --- link_evidence (R18) --------------------------------------------------------------------


def test_link_evidence_na_ordem_da_r18(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker, cnpj_factory: CnpjFactory
) -> None:
    company = make_company(cnpj=cnpj_factory.numeric())
    domain = _domain(db_session, run, "ordem-evidencia.example")
    link = _link(db_session, run, company, domain)
    achados = [
        _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.CITY_STATE,
            source_url="https://a.example/",
        ),
        _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.NAME_MATCH,
            source_url="https://a.example/",
        ),
        _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.CNPJ_OTHER_ROOT,
            source_url="https://z.example/",
        ),
        _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.CNPJ_EXACT,
            source_url="https://z.example/",
        ),
        _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.CNPJ_EXACT,
            source_url="https://a.example/",
        ),
        _evidence(
            db_session,
            run,
            domain,
            company,
            kind=EvidenceKind.CNPJ_SAME_ROOT,
            source_url="https://m.example/",
        ),
    ]
    _attach(db_session, run, link, achados)
    _evidence(
        db_session,
        run,
        domain,
        company,
        kind=EvidenceKind.AREA_CODE,
        source_url="https://nao-ligada.example/",
    )

    views = run(queries.link_evidence(db_session, link.id))

    assert [(view.kind, view.source_url) for view in views] == [
        (EvidenceKind.CNPJ_EXACT, "https://a.example/"),
        (EvidenceKind.CNPJ_EXACT, "https://z.example/"),
        (EvidenceKind.CNPJ_SAME_ROOT, "https://m.example/"),
        (EvidenceKind.CNPJ_OTHER_ROOT, "https://z.example/"),
        (EvidenceKind.NAME_MATCH, "https://a.example/"),
        (EvidenceKind.CITY_STATE, "https://a.example/"),
    ]
