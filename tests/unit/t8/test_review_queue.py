"""Linha da fila de revisão (spec 08, R20 e R18; plano T8-26). Sem banco e sem rede."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.domain.enums import DecidedBy, DomainLinkKind, DomainSource
from app.repositories.suppression import REDACTED, REDACTED_URL
from app.services.review.columns import REVIEW_QUEUE_COLUMNS
from app.services.review.queue import ReviewLinkData, build_review_row

_LINK_ID = UUID("3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11")
_VERIFICADO = datetime(2026, 12, 21, 10, 30, 5, tzinfo=UTC)


def _link(**overrides: object) -> ReviewLinkData:
    base = ReviewLinkData(
        company_domain_id=_LINK_ID,
        cnpj="11222333000181",
        razao_social="Alfa Ltda",
        nome_fantasia="Alfa",
        cidade="São Paulo",
        uf="SP",
        dominio="alfa.example",
        tipo_vinculo=DomainLinkKind.WEBSITE,
        vinculo_origem=DomainSource.HEURISTIC,
        decidido_por=DecidedBy.RULE,
        confianca=Decimal("0.90"),
        reasons=("name_match", "cnpj_not_found"),
        evidences=(("https://alfa.example/sobre", "Alfa Ltda, CNPJ 11.222.333/0001-81"),),
        dominio_compartilhado=False,
        versao_regra="domain-link-v1",
        verificado_em=_VERIFICADO,
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def _cell(row: tuple[str, ...], column: str) -> str:
    return row[REVIEW_QUEUE_COLUMNS.index(column)]


def test_linha_completa_tem_dezenove_celulas_na_ordem_de_r20() -> None:
    row = build_review_row(_link())

    assert len(row) == 19 == len(REVIEW_QUEUE_COLUMNS)
    assert row == (
        "3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11",
        "11222333000181",
        "Alfa Ltda",
        "Alfa",
        "São Paulo",
        "SP",
        "alfa.example",
        "WEBSITE",
        "HEURISTIC",
        "RULE",
        "0.90",
        "name_match; cnpj_not_found",
        "https://alfa.example/sobre",
        "Alfa Ltda, CNPJ 11.222.333/0001-81",
        "false",
        "domain-link-v1",
        "2026-12-21T10:30:05Z",
        "",
        "",
    )


def test_decisao_e_motivo_decisao_saem_sempre_vazios() -> None:
    row = build_review_row(_link(decidido_por=DecidedBy.HUMAN))

    assert _cell(row, "decisao") == ""
    assert _cell(row, "motivo_decisao") == ""


def test_motivos_unidos_por_ponto_e_virgula() -> None:
    row = build_review_row(_link(reasons=("name_match", "cnpj_not_found")))

    assert _cell(row, "motivos") == "name_match; cnpj_not_found"


def test_motivo_com_formula_sai_neutralizado_por_item_e_na_celula() -> None:
    row = build_review_row(_link(reasons=("name_match", "=cmd|' /C calc'!A0")))

    assert _cell(row, "motivos") == "name_match; '=cmd|' /C calc'!A0"


def test_url_suprimida_nao_entra_em_urls_evidencia() -> None:
    row = build_review_row(
        _link(
            evidences=(
                (REDACTED_URL, "x"),
                ("https://alfa.example/sobre", "y"),
            )
        )
    )

    assert _cell(row, "urls_evidencia") == "https://alfa.example/sobre"


def test_cinco_urls_saem_as_tres_mais_recentes_unidas_por_barra() -> None:
    urls = tuple((f"https://alfa.example/p{i}", "t") for i in range(1, 6))

    row = build_review_row(_link(evidences=urls))

    assert _cell(row, "urls_evidencia") == (
        "https://alfa.example/p1 | https://alfa.example/p2 | https://alfa.example/p3"
    )


def test_url_suprimida_nao_conta_para_o_limite_de_tres() -> None:
    evidences = (
        (REDACTED_URL, "x"),
        ("https://alfa.example/p1", "t"),
        ("https://alfa.example/p2", "t"),
        ("https://alfa.example/p3", "t"),
        ("https://alfa.example/p4", "t"),
    )

    row = build_review_row(_link(evidences=evidences))

    assert _cell(row, "urls_evidencia") == (
        "https://alfa.example/p1 | https://alfa.example/p2 | https://alfa.example/p3"
    )


def test_trecho_da_evidencia_redigida_sai_vazio() -> None:
    row = build_review_row(_link(evidences=(("https://alfa.example/sobre", REDACTED),)))

    assert _cell(row, "trecho_evidencia") == ""


def test_trecho_e_cortado_em_duzentos_caracteres() -> None:
    row = build_review_row(_link(evidences=(("https://alfa.example/sobre", "a" * 300),)))

    assert _cell(row, "trecho_evidencia") == "a" * 200


def test_trecho_com_formula_sai_neutralizado() -> None:
    row = build_review_row(_link(evidences=(("https://alfa.example/sobre", "=cmd|' /C calc'!A0"),)))

    assert _cell(row, "trecho_evidencia") == "'=cmd|' /C calc'!A0"


def test_trecho_vem_da_evidencia_mais_recente() -> None:
    row = build_review_row(
        _link(
            evidences=(
                ("https://alfa.example/nova", "trecho recente"),
                ("https://alfa.example/antiga", "trecho antigo"),
            )
        )
    )

    assert _cell(row, "trecho_evidencia") == "trecho recente"


def test_sem_evidencia_as_duas_celulas_saem_vazias() -> None:
    row = build_review_row(_link(evidences=()))

    assert _cell(row, "urls_evidencia") == ""
    assert _cell(row, "trecho_evidencia") == ""


def test_confianca_nula_sai_vazia() -> None:
    row = build_review_row(_link(confianca=None))

    assert _cell(row, "confianca") == ""


def test_confianca_sai_com_duas_casas() -> None:
    row = build_review_row(_link(confianca=Decimal("0.9")))

    assert _cell(row, "confianca") == "0.90"


def test_dominio_compartilhado_sai_em_minusculas() -> None:
    assert _cell(build_review_row(_link(dominio_compartilhado=True)), "dominio_compartilhado") == (
        "true"
    )
    assert _cell(build_review_row(_link(dominio_compartilhado=False)), "dominio_compartilhado") == (
        "false"
    )


def test_verificado_em_sai_em_iso_com_z() -> None:
    row = build_review_row(_link(verificado_em=_VERIFICADO))

    assert _cell(row, "verificado_em") == "2026-12-21T10:30:05Z"


def test_razao_social_com_formula_sai_com_apostrofo() -> None:
    row = build_review_row(_link(razao_social="=1"))

    assert _cell(row, "razao_social") == "'=1"


def test_nenhuma_celula_contem_literal_de_supressao() -> None:
    row = build_review_row(
        _link(evidences=((REDACTED_URL, REDACTED), ("https://alfa.example/sobre", "y")))
    )

    assert all(REDACTED not in cell and REDACTED_URL not in cell for cell in row)
