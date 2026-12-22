"""Planejamento do lote de empresas (spec 01 §8 test_companies.py, linhas 1 a 7; R2 a R6, R11)."""

from __future__ import annotations

import pytest

from app.domain.enums import ContactOrigin, ContactType
from app.services.ingestion.companies import BatchPlan, PlannedCompany, plan_batch
from app.services.ingestion.rows import CsvRow


def _row(line: int = 2, **cells: str) -> CsvRow:
    return CsvRow(line=line, cells=cells)


def _plan(rows: list[CsvRow], seen: set[str] | None = None) -> BatchPlan:
    return plan_batch(
        rows,
        seen_cnpjs=set() if seen is None else seen,
        is_free_domain=lambda _domain: False,
    )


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
