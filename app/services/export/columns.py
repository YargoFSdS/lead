"""Colunas do CSV de contatos (spec 08, §5.3; R16).

A ordem é a da tabela de R16. Os dois últimos nomes (`looks_personal`, `deobfuscated`)
foram acrescentados ao fim para não deslocar as demais colunas (ADR-0005).
"""

from __future__ import annotations

from typing import Final

CONTACT_EXPORT_COLUMNS: Final[tuple[str, ...]] = (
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
