"""Exportação de contatos (spec 08, §5.3).

Nesta etapa: os dataclasses da spec e os stubs de `load_page` e `iter_contact_rows`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.domain.enums import ContactOrigin, ContactType, Department
from app.domain.models import ContactScoreInput
from app.domain.ports import SuppressionChecker
from app.services.export.rows import Candidate


@dataclass(frozen=True)
class ContactExportFilters:
    import_id: UUID | None = None
    types: frozenset[ContactType] | None = None
    departments: frozenset[Department] | None = None
    min_score: int = 0
    include_invalid: bool = False
    origins: frozenset[ContactOrigin] | None = None  # None => todas as origens
    include_personal: bool = True


@dataclass
class ExportStats:
    rows: int = 0
    excluded: dict[str, int] = field(default_factory=dict)  # motivo -> quantidade


async def load_page(
    session: AsyncSession,
    filters: ContactExportFilters,
    *,
    after_cnpj: str | None,
    page_size: int,
) -> tuple[list[Candidate], str | None]:
    raise NotImplementedError("T8: load_page")


def iter_contact_rows(
    session_factory: async_sessionmaker[AsyncSession],
    checker: SuppressionChecker,
    scorer: Callable[[ContactScoreInput], int],
    clock: Clock,
    filters: ContactExportFilters,
    stats: ExportStats,
    *,
    page_size: int,
) -> AsyncIterator[tuple[str, ...]]:
    raise NotImplementedError("T8: iter_contact_rows")
