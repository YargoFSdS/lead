"""Planejamento do lote de empresas (spec 01 §8 test_companies.py, linhas 1 a 7; R2 a R6, R11)."""

from __future__ import annotations

import re

import pytest

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DomainLinkKind,
    DomainSource,
)
from app.services.ingestion import companies as companies_module
from app.services.ingestion.companies import (
    BatchPlan,
    PlannedCompany,
    PlannedContact,
    PlannedLink,
    plan_batch,
)
from app.services.ingestion.rows import CsvRow


def _row(line: int = 2, **cells: str) -> CsvRow:
    return CsvRow(line=line, cells=cells)


def _plan(rows: list[CsvRow], seen: set[str] | None = None, *, free: bool = False) -> BatchPlan:
    return plan_batch(
        rows,
        seen_cnpjs=set() if seen is None else seen,
        is_free_domain=lambda _domain: free,
    )


def _drop(plan: BatchPlan, suppressed: set[tuple[ContactType, str]]) -> BatchPlan:
    # Chamada pelo módulo para que a falta da função apareça como AttributeError na fase vermelha.
    return companies_module.drop_suppressed(plan, suppressed)


def test_cnpj_only_row_gives_one_company_without_contact_or_link() -> None:
    plan = _plan([_row(cnpj="11.222.333/0001-81")])

    assert plan.companies == (PlannedCompany("11222333000181", None, None, None, None),)
    assert plan.contacts == ()
    assert plan.links == ()
    assert plan.rejections == ()


@pytest.mark.parametrize("cnpj_cell", [None, "", "   "])
def test_missing_cnpj_is_rejected_as_import_cnpj_missing(cnpj_cell: str | None) -> None:
    cells: dict[str, str] = {"razao_social": "Exemplo Um"}
    if cnpj_cell is not None:
        cells["cnpj"] = cnpj_cell

    plan = _plan([CsvRow(line=2, cells=cells)])

    assert plan.rejections == ((2, "IMPORT_CNPJ_MISSING"),)
    assert plan.companies == ()


@pytest.mark.parametrize(
    ("cnpj", "reason"),
    [
        ("11222333000180", "CNPJ_CHECK_DIGIT"),
        ("1222333000181", "CNPJ_FORMAT"),
        ("12ABC34501DEX5", "CNPJ_FORMAT"),
        ("00000000000000", "CNPJ_REPEATED"),
    ],
)
def test_invalid_cnpj_is_rejected_with_the_reason_of_normalize(cnpj: str, reason: str) -> None:
    plan = _plan([_row(line=7, cnpj=cnpj)])

    assert plan.rejections == ((7, reason),)
    assert plan.companies == ()


def test_second_occurrence_in_file_is_rejected_and_its_fields_are_not_used() -> None:
    first = _row(line=2, cnpj="11.222.333/0001-81")
    second = _row(line=3, cnpj="11222333000181", razao_social="Segunda Ltda")

    plan = _plan([first, second])

    assert plan.companies == (PlannedCompany("11222333000181", None, None, None, None),)
    assert plan.rejections == ((3, "IMPORT_DUPLICATE_IN_FILE"),)


def test_cnpj_already_seen_in_previous_batch_is_rejected() -> None:
    plan = _plan([_row(cnpj="11.222.333/0001-81")], seen={"11222333000181"})

    assert plan.companies == ()
    assert plan.rejections == ((2, "IMPORT_DUPLICATE_IN_FILE"),)


def test_seen_cnpjs_receives_the_accepted_cnpjs() -> None:
    seen: set[str] = set()

    _plan([_row(line=2, cnpj="11.222.333/0001-81"), _row(line=3, cnpj="12ABC34501DE35")], seen)

    assert seen == {"11222333000181", "12ABC34501DE35"}


def test_cpf_inside_legal_name_is_removed() -> None:
    plan = _plan(
        [_row(cnpj="11222333000181", razao_social="MARIA EXEMPLO CPF 12345678909 COMERCIO")]
    )

    assert plan.companies[0].legal_name == "MARIA EXEMPLO COMERCIO"
    assert plan.cpf_removed == 1


def test_cpf_in_legal_name_and_trade_name_counts_two() -> None:
    plan = _plan(
        [
            _row(
                cnpj="11222333000181",
                razao_social="MARIA EXEMPLO CPF 12345678909 COMERCIO",
                nome_fantasia="EXEMPLO CPF 123.456.789-09",
            )
        ]
    )

    assert plan.cpf_removed == 2
    assert plan.companies[0].trade_name == "EXEMPLO"


_CPF_ESCONDIDO = [
    "JOAO 123.456.789-\u200b01",
    "MARIA 123.456.789\xad-01",
    "JOAO 123456789\ufeff01",
]


@pytest.mark.parametrize("nome", _CPF_ESCONDIDO)
def test_cpf_hidden_by_invisible_char_is_removed_from_both_names(nome: str) -> None:
    plan = _plan([_row(cnpj="11222333000181", razao_social=nome, nome_fantasia=nome)])

    company = plan.companies[0]
    for valor in (company.legal_name, company.trade_name):
        assert valor is not None
        assert sum(ch.isdigit() for ch in valor) < 11
        assert valor.endswith("JOAO") or valor.endswith("MARIA")
    assert plan.cpf_removed == 2


def test_names_without_cpf_count_zero() -> None:
    plan = _plan([_row(cnpj="11222333000181", razao_social="Exemplo Um", nome_fantasia="Exemplo")])

    assert plan.cpf_removed == 0


def test_text_fields_are_cleaned_and_uf_is_uppercased() -> None:
    plan = _plan(
        [
            _row(
                cnpj="11222333000181",
                razao_social="  Exemplo \t Um ",
                cidade=" Niterói ",
                uf="rj",
            )
        ]
    )

    company = plan.companies[0]
    assert company.legal_name == "Exemplo Um"
    assert company.city == "Niterói"
    assert company.state == "RJ"


def test_invalid_uf_is_dropped_with_warning() -> None:
    plan = _plan([_row(cnpj="11222333000181", uf="XX")])

    assert plan.companies[0].state is None
    assert plan.warnings["uf_invalid"] == 1


def test_legal_name_longer_than_255_is_truncated_with_warning() -> None:
    plan = _plan([_row(cnpj="11222333000181", razao_social="A" * 300)])

    assert len(plan.companies[0].legal_name or "") == 255
    assert plan.warnings["value_truncated"] == 1


def test_rejected_row_with_email_and_phone_yields_no_contact_nor_link() -> None:
    plan = _plan(
        [
            _row(
                cnpj="11222333000180",
                email="Contato@Empresa.Example",
                telefone="(21) 3000-0000",
                site="https://www.empresa.example",
            )
        ]
    )

    assert plan.rejections == ((2, "CNPJ_CHECK_DIGIT"),)
    assert plan.contacts == ()
    assert plan.links == ()
    assert ContactType.EMAIL not in {c.type for c in plan.contacts}
    assert ContactOrigin.IMPORT not in {c.origin for c in plan.contacts}


CNPJ = "11222333000181"
CONTACT_EMAIL = "contato@empresa.example"


def test_website_with_www_becomes_canonical_website_link() -> None:
    plan = _plan([_row(cnpj="11222333000181", website="https://www.empresa.example/home")])

    assert plan.links == (
        PlannedLink(CNPJ, "empresa.example", DomainLinkKind.WEBSITE, DomainSource.INFORMED, None),
    )


@pytest.mark.parametrize("website", ["ftp://interno/abc", "localhost", "http://192.0.2.10"])
def test_invalid_website_gives_no_link_and_warns(website: str) -> None:
    plan = _plan([_row(cnpj="11222333000181", website=website)])

    assert plan.links == ()
    assert plan.warnings["website_invalid"] == 1


def test_email_gives_import_contact_and_import_email_link() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="Contato@Empresa.Example")])

    assert plan.contacts == (
        PlannedContact(CNPJ, ContactType.EMAIL, CONTACT_EMAIL, ContactOrigin.IMPORT),
    )
    assert plan.links == (
        PlannedLink(
            CNPJ,
            "empresa.example",
            DomainLinkKind.EMAIL,
            DomainSource.IMPORT_EMAIL,
            (ContactType.EMAIL, CONTACT_EMAIL),
        ),
    )


def test_email_in_free_provider_gives_contact_but_no_link() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="Contato@Empresa.Example")], free=True)

    assert plan.contacts == (
        PlannedContact(CNPJ, ContactType.EMAIL, CONTACT_EMAIL, ContactOrigin.IMPORT),
    )
    assert plan.links == ()


def test_email_whose_domain_normalize_fqdn_refuses_gives_contact_but_no_link() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="Contato@Empresa.Internal")])

    assert plan.contacts == (
        PlannedContact(CNPJ, ContactType.EMAIL, "contato@empresa.internal", ContactOrigin.IMPORT),
    )
    assert plan.links == ()
    assert plan.warnings == {}


def test_email_link_uses_domain_normalized_by_normalize_fqdn() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="Contato@WWW.Empresa.Example")])

    assert plan.links == (
        PlannedLink(
            CNPJ,
            "empresa.example",
            DomainLinkKind.EMAIL,
            DomainSource.IMPORT_EMAIL,
            (ContactType.EMAIL, "contato@www.empresa.example"),
        ),
    )


def test_personal_looking_email_is_kept_as_import_contact() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="maria.silva@empresa.example")])

    assert plan.contacts == (
        PlannedContact(
            CNPJ, ContactType.EMAIL, "maria.silva@empresa.example", ContactOrigin.IMPORT
        ),
    )


def test_invalid_email_gives_no_contact_and_warns() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="sem-arroba")])

    assert plan.contacts == ()
    assert plan.warnings["email_invalid"] == 1


def test_valid_phone_gives_e164_import_contact() -> None:
    plan = _plan([_row(cnpj="11222333000181", telefone="(21) 3000-0000")])

    assert plan.contacts == (
        PlannedContact(CNPJ, ContactType.PHONE, "+552130000000", ContactOrigin.IMPORT),
    )


def test_invalid_phone_gives_no_contact_and_warns() -> None:
    plan = _plan([_row(cnpj="11222333000181", telefone="123")])

    assert plan.contacts == ()
    assert plan.warnings["phone_invalid"] == 1


def test_website_and_email_in_same_domain_give_two_links() -> None:
    plan = _plan(
        [
            _row(
                cnpj="11222333000181",
                website="https://empresa.example",
                email="contato@empresa.example",
            )
        ]
    )

    assert [(link.kind, link.fqdn) for link in plan.links] == [
        (DomainLinkKind.WEBSITE, "empresa.example"),
        (DomainLinkKind.EMAIL, "empresa.example"),
    ]


def test_drop_suppressed_removes_contact_and_derived_link_only() -> None:
    plan = _plan(
        [
            _row(
                cnpj="11222333000181",
                website="https://empresa.example",
                email="contato@empresa.example",
            )
        ]
    )
    before = (plan.companies, plan.contacts, plan.links, plan.rejections, dict(plan.warnings))

    dropped = _drop(plan, {(ContactType.EMAIL, CONTACT_EMAIL)})

    assert dropped.contacts == ()
    assert [link.kind for link in dropped.links] == [DomainLinkKind.WEBSITE]
    assert dropped.contacts_suppressed == 1
    assert dropped.companies == plan.companies
    assert dropped.rejections == plan.rejections
    assert (plan.companies, plan.contacts, plan.links, plan.rejections, dict(plan.warnings)) == (
        before
    )


def test_drop_suppressed_with_empty_set_returns_equal_plan() -> None:
    plan = _plan([_row(cnpj="11222333000181", email="contato@empresa.example")])

    assert _drop(plan, set()) == plan


def test_same_suppressed_email_in_two_companies_counts_two() -> None:
    plan = _plan(
        [
            _row(line=2, cnpj="11222333000181", email=CONTACT_EMAIL),
            _row(line=3, cnpj="12ABC34501DE35", email=CONTACT_EMAIL),
        ]
    )

    dropped = _drop(plan, {(ContactType.EMAIL, CONTACT_EMAIL)})

    assert dropped.contacts == ()
    assert dropped.links == ()
    assert dropped.contacts_suppressed == 2


_CPF_RESIDUAL = re.compile(r"(?<!\d)(?:\d[.\-]?){10}\d(?!\d)")

_CASOS_CPF_INVISIVEL = [
    "JOAO\u200b12345678901",
    "JOAO 123.456.789-01\u200b2",
    "JOAO 12345678901\u200b2024",
    "MEI 2\u200b123.456.789-01",
    "JOAO 123.456.789-01\u00adME",
    "JOAO SILVA 123.456.789-\u200b01",
    "JOAO SILVA 1234567890\u200b1",
    "MARIA 123.456.789\u00ad-01",
    "MARIA \u202e12345678901",
    "CPF 123\u2060.456.789-01 X",
    "JOAO 123456789\ufeff01",
]


@pytest.mark.parametrize("bruto", _CASOS_CPF_INVISIVEL)
def test_clean_name_never_keeps_a_cpf_hidden_by_invisible_characters(bruto: str) -> None:
    valor, _, removido = companies_module._clean_name(bruto)

    assert valor is not None
    assert _CPF_RESIDUAL.search(valor) is None
    assert removido == 1
