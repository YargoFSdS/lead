"""Tipos internos das regras de classificação (spec 05 §6.1). Só dados e um tipo; sem lógica.

Módulo interno da T5 (plano T5, P6): não é contrato público, por isso não aparece em `__init__`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.domain.enums import Department


class RuleKind(StrEnum):
    LOCAL_EXACT = "local-exact"
    LOCAL_TOKEN = "local-token"  # noqa: S105 (identificador de regra, não é senha)
    LOCAL_PREFIX = "local-prefix"
    STRUCTURED = "structured"
    CONTEXT_LABEL = "context-label"
    LOCAL_BRAND = "local-brand"
    PAGE_KIND = "page-kind"


# Confiança fixa por tipo de regra (spec 05 §6.1, R5 a R7 e R8).
CONFIDENCE: Final[Mapping[RuleKind, float]] = {
    RuleKind.LOCAL_EXACT: 0.95,
    RuleKind.LOCAL_TOKEN: 0.85,
    RuleKind.LOCAL_PREFIX: 0.75,
    RuleKind.STRUCTURED: 0.80,
    RuleKind.CONTEXT_LABEL: 0.70,
    RuleKind.LOCAL_BRAND: 0.60,
    RuleKind.PAGE_KIND: 0.50,
}


@dataclass(frozen=True, slots=True)
class RuleMatch:
    kind: RuleKind
    department: Department  # nunca UNKNOWN
