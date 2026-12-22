"""Métricas da classificação (spec 05 §5 e R10)."""

from collections.abc import Mapping
from decimal import Decimal

from app.domain.enums import Department


def unknown_rate(counts: Mapping[Department, int]) -> Decimal | None:
    raise NotImplementedError("T5: unknown_rate")
