"""Base de identidade e entrada do score da linha de contato (spec 08, R17; plano T8-22)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DomainLinkKind,
    DomainSource,
    EmailCheckStatus,
    EvidenceKind,
    IdentityBasis,
    PhoneCheckStatus,
)
from app.repositories.suppression import REDACTED_URL
from app.services.export.rows import (
    Candidate,
    LinkInfo,
    identity_basis,
    score_input,
    strongest_link,
)

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def link(
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
    decided_by: DecidedBy | None = DecidedBy.RULE,
    *,
    inherited: bool = False,
    evidence: frozenset[EvidenceKind] = frozenset(),
) -> LinkInfo:
    return LinkInfo(
        kind=kind,
        source=DomainSource.INFORMED,
        inherited=inherited,
        decided_by=decided_by,
        evidence_kinds=evidence,
    )


def candidate(**campos: object) -> Candidate:
    valores: dict[str, object] = {
        "cnpj": "11222333000181",
        "legal_name": "Empresa Alfa Ltda",
        "trade_name": None,
        "city": "Rio de Janeiro",
        "state": "RJ",
        "contact_type": ContactType.PHONE,
        "value": "+552133334444",
        "origin": ContactOrigin.SITE,
        "department": Department.GENERAL,
        "department_confidence": None,
        "looks_personal": False,
        "deobfuscated": False,
        "first_seen_at": T0,
        "last_seen_at": T0,
        "evidence_id": uuid4(),
        "evidence_url": "https://alfa.example/contato",
        "evidence_captured_at": T0,
        "domain_fqdn": "alfa.example",
        "domain_registrable": "alfa.example",
        "domain_is_shared": False,
        "links": (link(),),
        "check_status": None,
        "check_line_type": None,
        "check_checked_at": None,
        "check_expires_at": None,
    }
    valores.update(campos)
    return Candidate(**valores)  # type: ignore[arg-type]


# ---------- identity_basis (R17, tabela) ----------


@pytest.mark.parametrize(
    ("origem", "vinculos", "esperado"),
    [
        pytest.param(ContactOrigin.IMPORT, (), IdentityBasis.IMPORTED, id="linha1-import"),
        pytest.param(ContactOrigin.REGISTRY, (), IdentityBasis.IMPORTED, id="linha1b-registry"),
        pytest.param(
            ContactOrigin.SITE,
            (link(decided_by=DecidedBy.HUMAN),),
            IdentityBasis.HUMAN_REVIEW,
            id="linha2-humano",
        ),
        pytest.param(
            ContactOrigin.SITE,
            (link(inherited=True),),
            IdentityBasis.CNPJ_ROOT,
            id="linha3-herdado",
        ),
        pytest.param(
            ContactOrigin.SITE,
            (link(evidence=frozenset({EvidenceKind.CNPJ_SAME_ROOT})),),
            IdentityBasis.CNPJ_ROOT,
            id="linha3-mesma-raiz",
        ),
        pytest.param(
            ContactOrigin.SITE,
            (link(evidence=frozenset({EvidenceKind.CNPJ_EXACT})),),
            IdentityBasis.CNPJ_EXACT,
            id="linha4-cnpj-exato",
        ),
        pytest.param(
            ContactOrigin.SITE,
            (link(decided_by=DecidedBy.LLM),),
            IdentityBasis.LLM_CORROBORATED,
            id="linha5-llm",
        ),
        pytest.param(
            ContactOrigin.SITE,
            (link(decided_by=DecidedBy.RULE),),
            IdentityBasis.TWO_SIGNALS,
            id="linha6-regra",
        ),
        pytest.param(ContactOrigin.SITE, (), IdentityBasis.NONE, id="linha7-sem-vinculo"),
    ],
)
def test_identity_basis_segue_a_tabela_de_r17(
    origem: ContactOrigin, vinculos: tuple[LinkInfo, ...], esperado: IdentityBasis
) -> None:
    assert identity_basis(origem, vinculos) is esperado


def test_herdado_com_evidencia_exata_vira_cnpj_root() -> None:
    vinculo = link(inherited=True, evidence=frozenset({EvidenceKind.CNPJ_EXACT}))
    assert identity_basis(ContactOrigin.SITE, (vinculo,)) is IdentityBasis.CNPJ_ROOT


def test_regra_com_mesma_raiz_e_exata_vira_cnpj_exact() -> None:
    vinculo = link(
        decided_by=DecidedBy.RULE,
        evidence=frozenset({EvidenceKind.CNPJ_SAME_ROOT, EvidenceKind.CNPJ_EXACT}),
    )
    assert identity_basis(ContactOrigin.SITE, (vinculo,)) is IdentityBasis.CNPJ_EXACT


def test_dois_vinculos_llm_e_regra_exata_vira_cnpj_exact() -> None:
    vinculos = (
        link(DomainLinkKind.WEBSITE, DecidedBy.LLM),
        link(DomainLinkKind.EMAIL, DecidedBy.RULE, evidence=frozenset({EvidenceKind.CNPJ_EXACT})),
    )
    assert identity_basis(ContactOrigin.SITE, vinculos) is IdentityBasis.CNPJ_EXACT


# ---------- strongest_link ----------


def test_vinculo_humano_e_mais_forte_que_llm() -> None:
    llm = link(DomainLinkKind.WEBSITE, DecidedBy.LLM)
    humano = link(DomainLinkKind.WEBSITE, DecidedBy.HUMAN)
    assert strongest_link((llm, humano)) is humano


def test_empate_entre_website_e_email_escolhe_website() -> None:
    website = link(DomainLinkKind.WEBSITE, DecidedBy.RULE)
    email = link(DomainLinkKind.EMAIL, DecidedBy.RULE)
    assert strongest_link((email, website)) is website


def test_lista_vazia_devolve_none() -> None:
    assert strongest_link(()) is None


# ---------- score_input (R17) ----------


def test_has_evidence_verdadeiro_com_evidence_id() -> None:
    assert score_input(candidate(), NOW).has_evidence is True


def test_has_evidence_verdadeiro_com_evidencia_redigida() -> None:
    entrada = score_input(candidate(evidence_url=REDACTED_URL), NOW)
    assert entrada.has_evidence is True


def test_has_evidence_falso_sem_evidence_id() -> None:
    assert score_input(candidate(evidence_id=None), NOW).has_evidence is False


def test_suppressed_e_sempre_falso() -> None:
    assert score_input(candidate(), NOW).suppressed is False


@pytest.mark.parametrize(
    ("tipo", "valor", "origem", "dominio", "esperado"),
    [
        pytest.param(
            ContactType.PHONE,
            "+552133334444",
            ContactOrigin.SITE,
            "alfa.example",
            True,
            id="telefone-site",
        ),
        pytest.param(
            ContactType.EMAIL,
            "contato@alfa.example",
            ContactOrigin.SITE,
            "alfa.example",
            True,
            id="email-mesmo-dominio",
        ),
        pytest.param(
            ContactType.EMAIL,
            "contato@outra.example",
            ContactOrigin.SITE,
            "alfa.example",
            False,
            id="email-outro-dominio",
        ),
        pytest.param(
            ContactType.PHONE,
            "+552133334444",
            ContactOrigin.IMPORT,
            "alfa.example",
            False,
            id="import",
        ),
        pytest.param(
            ContactType.EMAIL,
            "contato@alfa.example",
            ContactOrigin.IMPORT,
            "alfa.example",
            False,
            id="import-email",
        ),
        pytest.param(
            ContactType.PHONE,
            "+552133334444",
            ContactOrigin.REGISTRY,
            "alfa.example",
            False,
            id="registry",
        ),
        pytest.param(
            ContactType.EMAIL,
            "contato@alfa.example",
            ContactOrigin.REGISTRY,
            "alfa.example",
            False,
            id="registry-email",
        ),
    ],
)
def test_published_on_company_domain(
    tipo: ContactType, valor: str, origem: ContactOrigin, dominio: str, esperado: bool
) -> None:
    entrada = score_input(
        candidate(contact_type=tipo, value=valor, origin=origem, domain_registrable=dominio),
        NOW,
    )
    assert entrada.published_on_company_domain is esperado


def test_sem_verificacao_check_status_e_expiracao_nulos() -> None:
    entrada = score_input(candidate(check_status=None, check_expires_at=None), NOW)
    assert entrada.check_status is None
    assert entrada.check_expires_at is None


def test_status_de_email_vira_email_check_status() -> None:
    entrada = score_input(
        candidate(
            contact_type=ContactType.EMAIL,
            value="contato@alfa.example",
            check_status="DELIVERABLE",
        ),
        NOW,
    )
    assert entrada.check_status is EmailCheckStatus.DELIVERABLE


def test_status_de_telefone_vira_phone_check_status() -> None:
    entrada = score_input(candidate(check_status="INVALID"), NOW)
    assert entrada.check_status is PhoneCheckStatus.INVALID


def test_expiracao_da_verificacao_e_repassada() -> None:
    expira = datetime(2027, 1, 10, tzinfo=UTC)
    entrada = score_input(candidate(check_status="FORMAT_VALID", check_expires_at=expira), NOW)
    assert entrada.check_expires_at == expira


def test_confianca_nula_vira_zero() -> None:
    assert score_input(candidate(department_confidence=None), NOW).department_confidence == 0.0


def test_confianca_decimal_vira_float() -> None:
    entrada = score_input(candidate(department_confidence=Decimal("0.75")), NOW)
    assert entrada.department_confidence == 0.75


@pytest.mark.parametrize(
    ("looks_personal", "deobfuscated"),
    [(False, False), (True, False), (False, True), (True, True)],
)
def test_looks_personal_e_deobfuscated_sao_repassados(
    looks_personal: bool, deobfuscated: bool
) -> None:
    entrada = score_input(candidate(looks_personal=looks_personal, deobfuscated=deobfuscated), NOW)
    assert entrada.looks_personal is looks_personal
    assert entrada.deobfuscated is deobfuscated


def test_now_e_repassado() -> None:
    assert score_input(candidate(), NOW).now == NOW


def test_identity_basis_vem_dos_vinculos_do_candidato() -> None:
    entrada = score_input(candidate(links=(link(decided_by=DecidedBy.LLM),)), NOW)
    assert entrada.identity_basis is IdentityBasis.LLM_CORROBORATED
