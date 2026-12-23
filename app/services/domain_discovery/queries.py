"""Leituras próprias da T3 (somente select, sem escrita)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DomainLinkKind
from app.services.domain_discovery.views import EvidenceView, LinkView, RegistryView


async def registry_contact_email_domains(session: AsyncSession, company_id: UUID) -> list[str]:
    raise NotImplementedError("T3: registry_contact_email_domains")


async def registry_view(session: AsyncSession, cnpj: str) -> RegistryView | None:
    raise NotImplementedError("T3: registry_view")


async def known_links(session: AsyncSession, company_id: UUID) -> list[LinkView]:
    raise NotImplementedError("T3: known_links")


async def link_view(
    session: AsyncSession, company_id: UUID, fqdn: str, kind: DomainLinkKind
) -> LinkView | None:
    raise NotImplementedError("T3: link_view")


async def has_new_signal(session: AsyncSession, company_id: UUID, *, since: datetime) -> bool:
    raise NotImplementedError("T3: has_new_signal")


async def root_confirmed_links(
    session: AsyncSession, cnpj_root: str, *, exclude_company_id: UUID
) -> list[LinkView]:
    raise NotImplementedError("T3: root_confirmed_links")


async def link_status_summary(session: AsyncSession, company_id: UUID) -> tuple[bool, bool]:
    raise NotImplementedError("T3: link_status_summary")


async def shared_among(session: AsyncSession, fqdns: Sequence[str]) -> set[str]:
    raise NotImplementedError("T3: shared_among")


async def rejected_fqdns(session: AsyncSession, company_id: UUID) -> set[str]:
    raise NotImplementedError("T3: rejected_fqdns")


async def matcher_eligible_links(
    session: AsyncSession, company_id: UUID, *, limit: int
) -> list[LinkView]:
    raise NotImplementedError("T3: matcher_eligible_links")


async def link_evidence(session: AsyncSession, link_id: UUID) -> list[EvidenceView]:
    raise NotImplementedError("T3: link_evidence")
