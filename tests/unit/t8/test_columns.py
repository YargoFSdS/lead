"""Colunas e formatos do CSV de exportação (spec 08, §5.3, R16, R17, R20, R21; plano T8-21).

Sem banco e sem rede.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

from app.services.export.columns import CONTACT_EXPORT_COLUMNS
from app.services.export.formatting import bool_cell, iso_z, ratio_cell
from app.services.review.columns import (
    REVIEW_DECISION_OPTIONAL_COLUMNS,
    REVIEW_DECISION_REQUIRED_COLUMNS,
    REVIEW_QUEUE_COLUMNS,
)

CONTACT_ESPERADAS = (
    "cnpj",
    "razao_social",
    "nome_fantasia",
    "cidade",
    "uf",
    "tipo_contato",
    "valor",
    "departamento",
    "confianca_departamento",
    "origin",
    "dominio",
    "vinculo_origem",
    "vinculo_herdado",
    "url_evidencia",
    "evidencia_em",
    "status_validacao",
    "tipo_linha",
    "verificado_em",
    "score",
    "primeira_vez_em",
    "ultima_vez_em",
    "looks_personal",
    "deobfuscated",
)

REVIEW_ESPERADAS = (
    "company_domain_id",
    "cnpj",
    "razao_social",
    "nome_fantasia",
    "cidade",
    "uf",
    "dominio",
    "tipo_vinculo",
    "vinculo_origem",
    "decidido_por",
    "confianca",
    "motivos",
    "urls_evidencia",
    "trecho_evidencia",
    "dominio_compartilhado",
    "versao_regra",
    "verificado_em",
    "decisao",
    "motivo_decisao",
)


def test_contact_export_columns_tem_23_nomes_na_ordem_da_spec() -> None:
    assert len(CONTACT_EXPORT_COLUMNS) == 23
    assert CONTACT_EXPORT_COLUMNS == CONTACT_ESPERADAS


def test_contact_export_columns_origin_no_indice_9_e_marcacoes_no_fim() -> None:
    assert CONTACT_EXPORT_COLUMNS[9] == "origin"
    assert CONTACT_EXPORT_COLUMNS[-2:] == ("looks_personal", "deobfuscated")


def test_contact_export_columns_nao_tem_origem_em_portugues_nem_campos_proibidos() -> None:
    assert "origem" not in CONTACT_EXPORT_COLUMNS
    for nome in CONTACT_EXPORT_COLUMNS:
        assert "ativo" not in nome
        assert "whatsapp" not in nome
        assert "titular" not in nome


def test_review_queue_columns_tem_19_nomes_na_ordem_da_spec() -> None:
    assert len(REVIEW_QUEUE_COLUMNS) == 19
    assert REVIEW_QUEUE_COLUMNS == REVIEW_ESPERADAS


def test_review_queue_columns_termina_com_decisao_e_motivo_decisao() -> None:
    assert REVIEW_QUEUE_COLUMNS[-2:] == ("decisao", "motivo_decisao")


def test_review_decision_columns_literais() -> None:
    assert REVIEW_DECISION_REQUIRED_COLUMNS == ("company_domain_id", "decisao")
    assert REVIEW_DECISION_OPTIONAL_COLUMNS == ("motivo_decisao",)


def test_iso_z_em_utc_formata_com_z() -> None:
    assert iso_z(datetime(2026, 12, 1, 10, 0, tzinfo=UTC)) == "2026-12-01T10:00:00Z"


def test_iso_z_converte_fuso_para_utc() -> None:
    fuso = timezone(timedelta(hours=-3))

    assert iso_z(datetime(2026, 12, 1, 7, 0, tzinfo=fuso)) == "2026-12-01T10:00:00Z"


def test_iso_z_remove_microssegundos() -> None:
    assert iso_z(datetime(2026, 12, 1, 10, 0, 5, 123456, tzinfo=UTC)) == "2026-12-01T10:00:05Z"


def test_iso_z_none_vira_texto_vazio() -> None:
    assert iso_z(None) == ""


def test_bool_cell_gera_true_ou_false_minusculos() -> None:
    assert bool_cell(True) == "true"
    assert bool_cell(False) == "false"


def test_ratio_cell_tem_duas_casas_decimais() -> None:
    assert ratio_cell(Decimal("0.9")) == "0.90"


def test_ratio_cell_none_vira_texto_vazio() -> None:
    assert ratio_cell(None) == ""
