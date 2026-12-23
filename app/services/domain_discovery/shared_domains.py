"""Domínio compartilhado por limiar de raízes (spec 03, R26, R27)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.domain_discovery.views import RegistryView


async def apply_root_threshold(
    session: AsyncSession, domain_id: UUID, *, threshold: int, now: datetime
) -> bool:
    raise NotImplementedError("T3: apply_root_threshold")


async def apply_registry_root_count(
    session: AsyncSession,
    domain_id: UUID,
    registry: RegistryView | None,
    *,
    threshold: int,
    now: datetime,
) -> bool:
    raise NotImplementedError("T3: apply_registry_root_count")
