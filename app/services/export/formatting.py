"""Formatação de células geradas pelo sistema (spec 08, R16 e R17).

Datas em ISO 8601 UTC sem microssegundos, booleanos em minúsculas, razões com duas casas.
Colunas geradas pelo sistema não passam por `sanitize_cell`: por construção não são perigosas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal


def iso_z(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        raise ValueError("datetime sem fuso: a spec exige tzinfo=UTC")
    utc = value.astimezone(UTC).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def bool_cell(value: bool) -> str:
    return "true" if value else "false"


def ratio_cell(value: Decimal | None) -> str:
    if value is None:
        return ""
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
