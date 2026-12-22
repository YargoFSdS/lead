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
    PhoneLineType,
)
from app.domain.models import ContactScoreInput
from app.repositories.suppression import REDACTED_URL
from app.services.export.columns import CONTACT_EXPORT_COLUMNS
from app.services.export.contacts import ContactExportFilters, ExportStats
from app.services.export.rows import (
    Candidate,
    LinkInfo,
    finish_page,
    identity_basis,
    is_invalid,
    pick_rows,
    score_input,
    strongest_link,
    to_cells,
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


# ---------- pick_rows (R13, R14) ----------


def test_pick_rows_dominio_compartilhado_fica_fora() -> None:
    stats = ExportStats()
    assert pick_rows([candidate(domain_is_shared=True)], stats) == []
    assert stats.excluded == {"shared_domain": 1}


@pytest.mark.parametrize("campos", [{"evidence_id": None}, {"evidence_url": ""}])
def test_pick_rows_site_sem_evidencia(campos: dict[str, object]) -> None:
    stats = ExportStats()
    assert pick_rows([candidate(**campos)], stats) == []
    assert stats.excluded == {"missing_evidence": 1}


def test_pick_rows_evidencia_redigida_fica() -> None:
    stats = ExportStats()
    c = candidate(evidence_url=REDACTED_URL)
    assert pick_rows([c], stats) == [c]
    assert stats.excluded == {}


@pytest.mark.parametrize("origem", [ContactOrigin.IMPORT, ContactOrigin.REGISTRY])
def test_pick_rows_origem_da_empresa_sem_evidencia_fica(origem: ContactOrigin) -> None:
    stats = ExportStats()
    c = candidate(origin=origem, evidence_id=None, evidence_url=None, domain_fqdn=None, links=())
    assert pick_rows([c], stats) == [c]
    assert stats.excluded == {}


@pytest.mark.parametrize("origem", [ContactOrigin.IMPORT, ContactOrigin.REGISTRY])
def test_pick_rows_dedup_prefere_site(origem: ContactOrigin) -> None:
    stats = ExportStats()
    empresa = candidate(origin=origem, evidence_id=None, evidence_url=None, domain_fqdn=None)
    site = candidate()
    assert pick_rows([empresa, site], stats) == [site]
    assert stats.excluded == {"duplicate": 1}


def test_pick_rows_dois_sites_menor_fqdn() -> None:
    stats = ExportStats()
    b = candidate(domain_fqdn="b.example")
    a = candidate(domain_fqdn="a.example")
    assert pick_rows([b, a], stats) == [a]
    assert stats.excluded == {"duplicate": 1}


def test_pick_rows_import_com_site_sem_evidencia_fica_import() -> None:
    stats = ExportStats()
    imp = candidate(origin=ContactOrigin.IMPORT, evidence_id=None, evidence_url=None)
    site = candidate(evidence_id=None)
    assert pick_rows([imp, site], stats) == [imp]
    assert stats.excluded == {"missing_evidence": 1}


def test_pick_rows_mesmo_valor_em_duas_empresas() -> None:
    stats = ExportStats()
    a = candidate(cnpj="11222333000181")
    b = candidate(cnpj="11444777000161")
    assert pick_rows([a, b], stats) == [a, b]
    assert stats.excluded == {}


# ---------- is_invalid (R15) ----------


@pytest.mark.parametrize(
    ("tipo", "status", "esperado"),
    [
        (ContactType.EMAIL, "SYNTAX_INVALID", True),
        (ContactType.EMAIL, "DOMAIN_INVALID", True),
        (ContactType.EMAIL, "UNDELIVERABLE", True),
        (ContactType.PHONE, "INVALID", True),
        (ContactType.EMAIL, "CATCH_ALL", False),
        (ContactType.EMAIL, "UNKNOWN", False),
        (ContactType.EMAIL, "TEMPORARY_ERROR", False),
        (ContactType.EMAIL, "NOT_CHECKED", False),
        (ContactType.EMAIL, "DELIVERABLE", False),
        (ContactType.PHONE, "FORMAT_VALID", False),
        (ContactType.PHONE, "UNKNOWN", False),
        (ContactType.PHONE, None, False),
        (ContactType.EMAIL, None, False),
    ],
)
def test_is_invalid(tipo: ContactType, status: str | None, esperado: bool) -> None:
    assert is_invalid(candidate(contact_type=tipo, check_status=status)) is esperado


# ---------- to_cells (R16, R18) ----------

COL = {nome: i for i, nome in enumerate(CONTACT_EXPORT_COLUMNS)}


def test_to_cells_site_completo() -> None:
    c = candidate(
        department_confidence=Decimal("0.5"),
        check_status="FORMAT_VALID",
        check_line_type=PhoneLineType.FIXED,
        check_checked_at=T0,
        looks_personal=True,
        links=(link(inherited=True),),
    )
    cel = to_cells(c, 77)
    assert len(cel) == 23
    assert cel[COL["cnpj"]] == "11222333000181"
    assert cel[COL["razao_social"]] == "Empresa Alfa Ltda"
    assert cel[COL["nome_fantasia"]] == ""
    assert cel[COL["tipo_contato"]] == "PHONE"
    assert cel[COL["valor"]] == "+552133334444"
    assert cel[COL["departamento"]] == "GENERAL"
    assert cel[COL["confianca_departamento"]] == "0.50"
    assert cel[COL["origin"]] == "SITE"
    assert cel[COL["dominio"]] == "alfa.example"
    assert cel[COL["vinculo_origem"]] == "INFORMED"
    assert cel[COL["vinculo_herdado"]] == "true"
    assert cel[COL["url_evidencia"]] == "https://alfa.example/contato"
    assert cel[COL["evidencia_em"]] == "2026-12-01T09:00:00Z"
    assert cel[COL["status_validacao"]] == "FORMAT_VALID"
    assert cel[COL["tipo_linha"]] == "FIXED"
    assert cel[COL["verificado_em"]] == "2026-12-01T09:00:00Z"
    assert cel[COL["score"]] == "77"
    assert cel[COL["primeira_vez_em"]] == "2026-12-01T09:00:00Z"
    assert cel[COL["looks_personal"]] == "true"
    assert cel[COL["deobfuscated"]] == "false"


@pytest.mark.parametrize("origem", [ContactOrigin.IMPORT, ContactOrigin.REGISTRY])
def test_to_cells_origem_da_empresa_sem_colunas_de_site(origem: ContactOrigin) -> None:
    c = candidate(
        origin=origem,
        evidence_id=None,
        evidence_url=None,
        evidence_captured_at=None,
        domain_fqdn=None,
        links=(),
    )
    cel = to_cells(c, 10)
    assert cel[COL["origin"]] == origem.value
    assert all(cel[i] == "" for i in range(10, 15))


def test_to_cells_sem_verificacao() -> None:
    email = to_cells(candidate(contact_type=ContactType.EMAIL, value="a@alfa.example"), 1)
    fone = to_cells(candidate(), 1)
    assert email[COL["status_validacao"]] == "NOT_CHECKED"
    assert fone[COL["status_validacao"]] == "UNKNOWN"
    assert email[COL["verificado_em"]] == fone[COL["verificado_em"]] == ""


def test_to_cells_tipo_linha_so_em_telefone() -> None:
    email = candidate(
        contact_type=ContactType.EMAIL,
        value="a@alfa.example",
        check_status="DELIVERABLE",
        check_line_type=PhoneLineType.MOBILE,
    )
    assert to_cells(email, 1)[COL["tipo_linha"]] == ""


def test_to_cells_evidencia_redigida() -> None:
    cel = to_cells(candidate(evidence_url=REDACTED_URL), 1)
    assert cel[COL["url_evidencia"]] == ""
    assert cel[COL["evidencia_em"]] == "2026-12-01T09:00:00Z"
    assert not any("about:suprimido" in x or "[suprimido]" in x for x in cel)


def test_to_cells_vinculo_do_mais_forte() -> None:
    fraco = link(decided_by=DecidedBy.RULE, inherited=True)
    forte = LinkInfo(
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.SEARCH,
        inherited=False,
        decided_by=DecidedBy.HUMAN,
        evidence_kinds=frozenset(),
    )
    cel = to_cells(candidate(links=(fraco, forte)), 1)
    assert cel[COL["vinculo_origem"]] == "SEARCH"
    assert cel[COL["vinculo_herdado"]] == "false"


def test_to_cells_sanitiza() -> None:
    email = to_cells(
        candidate(
            contact_type=ContactType.EMAIL, value="+promo@empresa-alfa.example", legal_name="=1+1"
        ),
        1,
    )
    assert email[COL["valor"]] == "'+promo@empresa-alfa.example"
    assert email[COL["razao_social"]] == "'=1+1"
    assert to_cells(candidate(), 1)[COL["valor"]] == "+552133334444"


# ---------- finish_page (R15, R17) ----------


class Scorer:
    def __init__(self, padrao: int = 100) -> None:
        self.padrao = padrao
        self.chamadas: list[ContactScoreInput] = []

    def __call__(self, entrada: ContactScoreInput) -> int:
        self.chamadas.append(entrada)
        return self.padrao


def test_finish_page_suprimido_nao_chama_scorer() -> None:
    stats = ExportStats()
    c = candidate()
    scorer = Scorer()
    out = finish_page(
        [c], {(ContactType.PHONE, c.value)}, scorer, ContactExportFilters(), NOW, stats
    )
    assert out == []
    assert stats.excluded == {"suppressed": 1}
    assert scorer.chamadas == []


def test_finish_page_invalido() -> None:
    c = candidate(check_status="INVALID")
    stats = ExportStats()
    assert finish_page([c], set(), Scorer(), ContactExportFilters(), NOW, stats) == []
    assert stats.excluded == {"invalid": 1}
    stats = ExportStats()
    out = finish_page([c], set(), Scorer(), ContactExportFilters(include_invalid=True), NOW, stats)
    assert len(out) == 1
    assert out[0][COL["status_validacao"]] == "INVALID"
    assert stats.rows == 1


def test_finish_page_min_score() -> None:
    chamadas: list[ContactScoreInput] = []
    # o scorer não recebe o valor; distingue pelo departamento
    a = candidate(value="+552133334441", department=Department.SALES)
    b = candidate(value="+552133334442", department=Department.GENERAL)

    def scorer(entrada: ContactScoreInput) -> int:
        chamadas.append(entrada)
        return 80 if entrada.department is Department.SALES else 40

    stats = ExportStats()
    out = finish_page([a, b], set(), scorer, ContactExportFilters(min_score=50), NOW, stats)
    assert [x[COL["valor"]] for x in out] == ["+552133334441"]
    assert stats.excluded == {"below_min_score": 1}
    assert stats.rows == 1
    assert len(chamadas) == 2
    assert all(x.now == NOW for x in chamadas)


def test_finish_page_ordem_binaria_e_rows() -> None:
    cs = [
        candidate(cnpj="22", value="+552133334444"),
        candidate(cnpj="11", contact_type=ContactType.PHONE, value="+552133334445"),
        candidate(cnpj="11", contact_type=ContactType.EMAIL, value="b@alfa.example"),
        candidate(cnpj="11", contact_type=ContactType.EMAIL, value="B@alfa.example"),
    ]
    stats = ExportStats()
    out = finish_page(cs, set(), Scorer(), ContactExportFilters(), NOW, stats)
    chaves = [(x[COL["cnpj"]], x[COL["tipo_contato"]], x[COL["valor"]]) for x in out]
    assert chaves == [
        ("11", "EMAIL", "B@alfa.example"),
        ("11", "EMAIL", "b@alfa.example"),
        ("11", "PHONE", "+552133334445"),
        ("22", "PHONE", "+552133334444"),
    ]
    assert stats.rows == 4
