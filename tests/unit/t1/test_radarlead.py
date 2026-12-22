"""Lista do RadarLead: funções puras (spec 01 §8, ADR-0008; R21, R22, R23, R25, R26)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.core.normalize import normalize_phone_br
from app.domain.enums import ContactOrigin, ContactType, DomainLinkKind, DomainSource
from app.services.ingestion import companies as companies_module
from app.services.ingestion.companies import (
    BatchPlan,
    PlannedCompany,
    PlannedContact,
    PlannedLink,
    plan_batch,
)
from app.services.ingestion.radarlead import (
    RADARLEAD_KNOWN_COLUMNS,
    RADARLEAD_USED_COLUMNS,
    RadarLeadRow,
    classify_lead_state,
    is_plain_phone_cell,
    is_radarlead_header,
    to_generic_row,
    unprotect_cell,
)
from app.services.ingestion.rows import CsvRow

_CABECALHO = Path(__file__).resolve().parents[2] / "fixtures" / "t1" / "radarlead"
_CABECALHO_REAL = _CABECALHO / "cabecalho_real.csv"


def _colunas_do_cabecalho_real() -> list[str]:
    texto = _CABECALHO_REAL.read_text(encoding="utf-8-sig")
    cabecalho = next(csv.reader(texto.splitlines()))
    return [nome.strip().lower() for nome in cabecalho]


# --- R21: reconhecimento pelo cabeçalho ---------------------------------------------------------


def test_real_header_of_34_columns_is_radarlead() -> None:
    assert is_radarlead_header(_colunas_do_cabecalho_real()) is True


def test_only_the_four_signature_columns_is_radarlead() -> None:
    assert is_radarlead_header(["id", "cnpj", "estado", "via/origem"]) is True


def test_header_without_id_is_not_radarlead() -> None:
    assert is_radarlead_header(["cnpj", "estado", "via/origem"]) is False


def test_header_without_estado_is_not_radarlead() -> None:
    assert is_radarlead_header(["id", "cnpj", "via/origem"]) is False


def test_header_without_via_origem_is_not_radarlead() -> None:
    assert is_radarlead_header(["id", "cnpj", "estado"]) is False


def test_generic_header_is_not_radarlead() -> None:
    assert is_radarlead_header(["cnpj", "razao_social", "email"]) is False


def test_known_columns_have_34_items_and_match_the_fixture_header() -> None:
    assert len(RADARLEAD_KNOWN_COLUMNS) == 34
    assert frozenset(_colunas_do_cabecalho_real()) == RADARLEAD_KNOWN_COLUMNS


def test_used_columns_have_11_items_and_are_inside_the_known_ones() -> None:
    assert len(RADARLEAD_USED_COLUMNS) == 11
    assert RADARLEAD_USED_COLUMNS <= RADARLEAD_KNOWN_COLUMNS


# --- R23: apóstrofo de proteção ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        (None, None),
        ("'+55 48 99999-0003", "+55 48 99999-0003"),
        ("'=SOMA(A1)", "=SOMA(A1)"),
        ("'-x", "-x"),
        ("'@x", "@x"),
        ("'  =x", "  =x"),
        ("''+55", "'+55"),
        ("'Aspas Barbearia", "'Aspas Barbearia"),
        ("Barbearia", "Barbearia"),
        ("", ""),
        ("'", "'"),
        ("'\t=x", "\t=x"),
        ("'\rx", "\rx"),
    ],
)
def test_unprotect_cell_removes_only_the_protection_apostrophe(
    entrada: str | None, saida: str | None
) -> None:
    assert unprotect_cell(entrada) == saida


# --- R26: estado do lead ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        ("confirmado", "confirmed"),
        (" Confirmado ", "confirmed"),
        ("indício", "hint"),
        ("indicio", "hint"),
        ("INDÍCIO", "hint"),
        ("não achado", "not_found"),
        ("nao achado", "not_found"),
        (None, "other"),
        ("", "other"),
        ("Outro Valor", "other"),
    ],
)
def test_classify_lead_state_maps_the_four_states(entrada: str | None, saida: str) -> None:
    assert classify_lead_state(entrada) == saida


# --- R22: mapeamento para as chaves do CSV genérico ---------------------------------------------


def test_to_generic_row_maps_the_radarlead_columns() -> None:
    row = to_generic_row(
        CsvRow(
            line=5,
            cells={
                "cnpj": "11.222.333/0001-81",
                "razão social": "'=Exemplo",
                "nome": "Barbearia",
                "município": "Lages",
                "uf": "sc",
                "site": "x.example",
                "e-mail": "a@b.example",
                "telefone": "1",
                "telefone 2": "2",
                "whatsapp": "'+55 48 99999-0003",
                "estado": "indício",
            },
        )
    )

    assert row.row.line == 5
    assert dict(row.row.cells) == {
        "cnpj": "11.222.333/0001-81",
        "razao_social": "=Exemplo",
        "nome_fantasia": "Barbearia",
        "cidade": "Lages",
        "uf": "sc",
        "website": "x.example",
        "email": "a@b.example",
        "telefone": "1",
    }
    assert row.phone_2 == "2"
    assert row.whatsapp == "+55 48 99999-0003"
    assert row.lead_state == "hint"


def test_to_generic_row_ignores_generic_keys_that_radarlead_does_not_use() -> None:
    row = to_generic_row(CsvRow(line=7, cells={"email": "a@b.example", "website": "x.example"}))

    assert dict(row.row.cells) == {}
    assert row.phone_2 is None
    assert row.whatsapp is None
    assert row.lead_state == "other"


# --- R25: coluna WhatsApp (D1: só para essa coluna) ---------------------------------------------


@pytest.mark.parametrize(
    "texto",
    ["+55 48 99999-0003", "48999990001", "(48) 99999-0001", "48.99999.0001"],
)
def test_is_plain_phone_cell_accepts_digits_spaces_and_phone_marks(texto: str) -> None:
    assert is_plain_phone_cell(texto) is True


@pytest.mark.parametrize(
    "texto",
    ["https://wa.me/5548999990003", "wa.me/55", "ramal 12", ""],
)
def test_is_plain_phone_cell_rejects_links_letters_and_empty(texto: str) -> None:
    assert is_plain_phone_cell(texto) is False


# --- plan_radarlead_batch (spec 01 §8, tabela de to_generic_row / plan_radarlead_batch) ---------
#
# Chamado pelo módulo para que a falta da função apareça como AttributeError na fase vermelha.

_CNPJ = "11222333000181"


def _lead(cells: dict[str, str], line: int = 2) -> RadarLeadRow:
    return to_generic_row(CsvRow(line=line, cells=cells))


def _plan(
    leads: list[RadarLeadRow],
    seen: set[str] | None = None,
    *,
    free: bool = False,
) -> BatchPlan:
    return companies_module.plan_radarlead_batch(
        leads,
        seen_cnpjs=set() if seen is None else seen,
        is_free_domain=lambda _domain: free,
    )


def test_row_with_cnpj_and_names_gives_company_with_state_and_city() -> None:
    plan = _plan(
        [
            _lead(
                {
                    "cnpj": "11.222.333/0001-81",
                    "razão social": "Exemplo Um Ltda",
                    "nome": "Barbearia Um",
                    "município": "Florianópolis",
                    "uf": "sc",
                }
            )
        ]
    )

    assert plan.companies == (
        PlannedCompany(_CNPJ, "Exemplo Um Ltda", "Barbearia Um", "Florianópolis", "SC"),
    )
    assert plan.contacts == ()
    assert plan.links == ()


def test_email_gives_registry_contact_and_no_link() -> None:
    plan = _plan([_lead({"cnpj": "11.222.333/0001-81", "e-mail": "contato@empresa.example"})])

    assert plan.contacts == (
        PlannedContact(_CNPJ, ContactType.EMAIL, "contato@empresa.example", ContactOrigin.REGISTRY),
    )
    assert plan.links == ()


def test_invalid_email_gives_no_contact_and_one_warning() -> None:
    plan = _plan([_lead({"cnpj": "11.222.333/0001-81", "e-mail": "isto-nao-e-email"})])

    assert plan.contacts == ()
    assert plan.warnings == {"email_invalid": 1}
    assert len(plan.companies) == 1


@pytest.mark.parametrize("free", [True, False])
def test_email_in_free_provider_gives_registry_contact_and_no_link(free: bool) -> None:
    plan = _plan(
        [_lead({"cnpj": "11.222.333/0001-81", "e-mail": "contato@provedor.example"})],
        free=free,
    )

    assert plan.contacts == (
        PlannedContact(
            _CNPJ, ContactType.EMAIL, "contato@provedor.example", ContactOrigin.REGISTRY
        ),
    )
    assert plan.links == ()


def test_telephones_give_two_registry_contacts() -> None:
    plan = _plan(
        [
            _lead(
                {
                    "cnpj": "11.222.333/0001-81",
                    "telefone": "(48) 99999-0001",
                    "telefone 2": "(48) 3000-0002",
                }
            )
        ]
    )

    assert plan.contacts == (
        PlannedContact(_CNPJ, ContactType.PHONE, "+5548999990001", ContactOrigin.REGISTRY),
        PlannedContact(_CNPJ, ContactType.PHONE, "+554830000002", ContactOrigin.REGISTRY),
    )


def test_whatsapp_with_protection_apostrophe_gives_import_contact() -> None:
    plan = _plan(
        [_lead({"cnpj": "11.222.333/0001-81", "whatsapp": "'+55 48 99999-0003"})],
    )

    assert plan.contacts == (
        PlannedContact(_CNPJ, ContactType.PHONE, "+5548999990003", ContactOrigin.IMPORT),
    )
    assert plan.warnings == {}


def test_whatsapp_link_gives_no_contact_and_warns() -> None:
    plan = _plan(
        [_lead({"cnpj": "11.222.333/0001-81", "whatsapp": "https://wa.me/5548999990003"})],
    )

    assert plan.contacts == ()
    assert plan.warnings == {"whatsapp_invalid": 1}


def test_characterization_phonenumbers_accepts_the_whatsapp_link() -> None:
    # Por que is_plain_phone_cell existe (D1): normalize_phone_br não recusa o link.
    assert normalize_phone_br("https://wa.me/5548999990003") is not None


def test_whatsapp_with_phone_shape_that_does_not_normalize_warns() -> None:
    plan = _plan([_lead({"cnpj": "11.222.333/0001-81", "whatsapp": "48 9"})])

    assert plan.contacts == ()
    assert plan.warnings == {"whatsapp_invalid": 1}


def test_contacts_of_a_row_follow_email_phone_phone2_whatsapp_order() -> None:
    plan = _plan(
        [
            _lead(
                {
                    "cnpj": "11.222.333/0001-81",
                    "whatsapp": "48999990003",
                    "telefone 2": "(48) 3000-0002",
                    "telefone": "(48) 99999-0001",
                    "e-mail": "contato@empresa.example",
                }
            )
        ]
    )

    assert [(c.type, c.value, c.origin) for c in plan.contacts] == [
        (ContactType.EMAIL, "contato@empresa.example", ContactOrigin.REGISTRY),
        (ContactType.PHONE, "+5548999990001", ContactOrigin.REGISTRY),
        (ContactType.PHONE, "+554830000002", ContactOrigin.REGISTRY),
        (ContactType.PHONE, "+5548999990003", ContactOrigin.IMPORT),
    ]


def test_same_phone_in_telefone_and_whatsapp_gives_one_registry_contact() -> None:
    plan = _plan(
        [
            _lead(
                {
                    "cnpj": "11.222.333/0001-81",
                    "telefone": "(48) 99999-0001",
                    "whatsapp": "48999990001",
                }
            )
        ]
    )

    assert plan.contacts == (
        PlannedContact(_CNPJ, ContactType.PHONE, "+5548999990001", ContactOrigin.REGISTRY),
    )
    assert plan.warnings == {}


def test_telefone_and_telefone2_equal_give_one_contact_and_no_warning() -> None:
    plan = _plan(
        [
            _lead(
                {
                    "cnpj": "11.222.333/0001-81",
                    "telefone": "(48) 99999-0001",
                    "telefone 2": "(48) 99999-0001",
                }
            )
        ]
    )

    assert plan.contacts == (
        PlannedContact(_CNPJ, ContactType.PHONE, "+5548999990001", ContactOrigin.REGISTRY),
    )
    assert plan.warnings == {}


def test_invalid_telefone_and_telefone2_count_two_phone_warnings() -> None:
    plan = _plan([_lead({"cnpj": "11.222.333/0001-81", "telefone": "123", "telefone 2": "456"})])

    assert plan.contacts == ()
    assert plan.warnings == {"phone_invalid": 2}


def test_site_gives_website_link_with_www_removed() -> None:
    plan = _plan([_lead({"cnpj": "11.222.333/0001-81", "site": "https://www.empresa.example/"})])

    assert plan.links == (
        PlannedLink(
            _CNPJ,
            "empresa.example",
            DomainLinkKind.WEBSITE,
            DomainSource.INFORMED,
            None,
        ),
    )


def test_missing_cnpj_is_rejected_even_with_other_cells_filled() -> None:
    plan = _plan(
        [_lead({"cnpj": "", "razão social": "Exemplo", "e-mail": "a@empresa.example"})],
    )

    assert plan.rejections == ((2, "IMPORT_CNPJ_MISSING"),)
    assert plan.companies == ()
    assert plan.contacts == ()


def test_lead_state_counts_accepted_rows_only() -> None:
    plan = _plan(
        [
            _lead({"cnpj": "11.222.333/0001-81", "estado": "indício"}, line=2),
            _lead({"cnpj": "", "estado": "indício"}, line=3),
        ]
    )

    assert plan.lead_states == {"hint": 1}


def test_repeated_cnpj_is_rejected_and_only_first_counts_lead_state() -> None:
    plan = _plan(
        [
            _lead({"cnpj": "11.222.333/0001-81", "estado": "confirmado"}, line=2),
            _lead({"cnpj": "11222333000181", "estado": "indício"}, line=3),
        ]
    )

    assert plan.rejections == ((3, "IMPORT_DUPLICATE_IN_FILE"),)
    assert len(plan.companies) == 1
    assert plan.lead_states == {"confirmed": 1}


def test_cpf_in_legal_name_is_removed_and_counted() -> None:
    plan = _plan(
        [_lead({"cnpj": "11.222.333/0001-81", "razão social": "MARIA EXEMPLO 12345678909"})],
    )

    assert plan.companies == (PlannedCompany(_CNPJ, "MARIA EXEMPLO", None, None, None),)
    assert plan.cpf_removed == 1


@pytest.mark.parametrize(
    "nome", ["JOAO 123.456.789-\u200b01", "MARIA 123.456.789\xad-01", "JOAO 123456789\ufeff01"]
)
def test_cpf_hidden_by_invisible_char_is_removed_in_the_list_path(nome: str) -> None:
    plan = _plan([_lead({"cnpj": "11.222.333/0001-81", "razão social": nome, "nome": nome})])

    company = plan.companies[0]
    for valor in (company.legal_name, company.trade_name):
        assert valor is not None
        assert sum(ch.isdigit() for ch in valor) < 11
    assert plan.cpf_removed == 2


def test_generic_keys_only_give_no_contact_and_no_link() -> None:
    plan = _plan(
        [
            _lead(
                {
                    "cnpj": "11.222.333/0001-81",
                    "email": "contato@empresa.example",
                    "website": "https://empresa.example",
                }
            )
        ]
    )

    assert plan.contacts == ()
    assert plan.links == ()


def test_plan_batch_keeps_import_origin_and_import_email_link() -> None:
    # Regressão: o CSV genérico não muda com a função da lista do RadarLead.
    plan = plan_batch(
        [CsvRow(line=2, cells={"cnpj": "11.222.333/0001-81", "email": "contato@empresa.example"})],
        seen_cnpjs=set(),
        is_free_domain=lambda _domain: False,
    )

    assert plan.contacts == (
        PlannedContact(_CNPJ, ContactType.EMAIL, "contato@empresa.example", ContactOrigin.IMPORT),
    )
    assert plan.links == (
        PlannedLink(
            _CNPJ,
            "empresa.example",
            DomainLinkKind.EMAIL,
            DomainSource.IMPORT_EMAIL,
            (ContactType.EMAIL, "contato@empresa.example"),
        ),
    )
    assert plan.lead_states == {}
