"""Domínio compartilhado por limiar de raízes (spec 03, R26, R27)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import SharedReason
from app.repositories import domains as domains_repo
from app.repositories.models import DomainRow
from app.services.domain_discovery.views import RegistryView


async def _is_shared(session: AsyncSession, domain_id: UUID) -> bool:
    """Lê `domains.is_shared` na própria transação (R27: antes de chamar `mark_shared`)."""
    return bool(await session.scalar(select(DomainRow.is_shared).where(DomainRow.id == domain_id)))


async def apply_root_threshold(
    session: AsyncSession, domain_id: UUID, *, threshold: int, now: datetime
) -> bool:
    """Marca o domínio se as raízes com vínculo passam do limiar (R27).

    Devolve `True` só quando marcou agora; quem chama soma `domain.shared`.
    """
    if await _is_shared(session, domain_id):
        return False
    roots = await domains_repo.count_linked_roots(session, domain_id)
    if roots <= threshold:
        return False
    await domains_repo.mark_shared(session, domain_id, SharedReason.LINK_ROOT_COUNT, now=now)
    return True


async def apply_registry_root_count(
    session: AsyncSession,
    domain_id: UUID,
    registry: RegistryView | None,
    *,
    threshold: int,
    now: datetime,
) -> bool:
    """Rede de segurança do cadastro para candidato `REGISTRY_EMAIL` (R26).

    Sem registro ou com contagem nula não marca. Devolve `True` só quando marcou agora.
    """
    if registry is None or registry.email_domain_root_count is None:
        return False
    if registry.email_domain_root_count <= threshold:
        return False
    if await _is_shared(session, domain_id):
        return False
    await domains_repo.mark_shared(session, domain_id, SharedReason.REGISTRY_ROOT_COUNT, now=now)
    return True
