"""Métricas da classificação (spec 05 §5 e R10)."""

from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal

from app.domain.enums import Department

_QUANTUM = Decimal("0.0001")


def unknown_rate(counts: Mapping[Department, int]) -> Decimal | None:
    """Fração de contatos em `UNKNOWN`, com 4 casas; None quando não há contatos."""
    if any(quantidade < 0 for quantidade in counts.values()):
        raise ValueError("contagem de departamento não pode ser negativa")
    total = sum(counts.values())
    if total == 0:
        return None
    unknown = counts.get(Department.UNKNOWN, 0)
    return (Decimal(unknown) / Decimal(total)).quantize(_QUANTUM, rounding=ROUND_HALF_UP)
