"""Registro de uso de provedores (spec 00 §5.7, `provider_usage.py`; R18)."""

from __future__ import annotations

import math
import uuid
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.usage import validate_metadata
from app.domain.constants import OPERATIONS
from app.repositories.models import ProviderUsageRow
from app.repositories.types import ProviderUsageCreate


def _check(units: int, cost: Decimal) -> None:
    if units < 0:
        raise ValueError("units deve ser não negativo")
    if not cost.is_finite() or cost < 0:
        raise ValueError("custo deve ser um valor finito e não negativo")


async def record_usage(session: AsyncSession, data: ProviderUsageCreate, *, now: datetime) -> UUID:
    """Grava a linha com custo real nulo (chamada em curso ou reserva órfã)."""
    if data.operation not in OPERATIONS:
        raise ValueError("operation fora de OPERATIONS")
    _check(data.units, data.estimated_cost_usd)
    usage_id = uuid.uuid4()
    session.add(
        ProviderUsageRow(
            id=usage_id,
            job_id=data.job_id,
            provider=data.provider,
            operation=data.operation,
            units=data.units,
            estimated_cost_usd=data.estimated_cost_usd,
            actual_cost_usd=None,
            metadata_minimized={},
            created_at=now,
        )
    )
    await session.flush()
    return usage_id


async def settle_usage(
    session: AsyncSession,
    usage_id: UUID,
    *,
    units: int,
    actual_cost_usd: Decimal,
    metadata_minimized: Mapping[str, str | int | float | bool],
) -> None:
    """Completa `units`, custo real e metadados da linha."""
    _check(units, actual_cost_usd)
    for value in metadata_minimized.values():
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("metadado numérico deve ser finito")
    validate_metadata(dict(metadata_minimized))  # type: ignore[arg-type]
    await session.execute(
        update(ProviderUsageRow)
        .where(ProviderUsageRow.id == usage_id)
        .values(
            units=units,
            actual_cost_usd=actual_cost_usd,
            metadata_minimized=dict(metadata_minimized),
        )
    )
