"""Colunas da fila de revisão e do CSV de decisões (spec 08, §5.3; R20 e R21).

`REVIEW_QUEUE_COLUMNS` é a ordem de R20. As duas últimas (`decisao`, `motivo_decisao`) saem
sempre vazias na exportação e são preenchidas pelo revisor no arquivo de volta.
"""

from __future__ import annotations

from typing import Final

REVIEW_QUEUE_COLUMNS: Final[tuple[str, ...]] = (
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
REVIEW_DECISION_REQUIRED_COLUMNS: Final[tuple[str, ...]] = ("company_domain_id", "decisao")
REVIEW_DECISION_OPTIONAL_COLUMNS: Final[tuple[str, ...]] = ("motivo_decisao",)
