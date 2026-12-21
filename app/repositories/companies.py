"""Repositório de empresas (spec 00 §5.7, `companies.py`; R16, R15)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import Executable, and_, case, false, func, literal_column, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import cnpj_is_head, cnpj_root
from app.domain.enums import CompanyDomainState, Eligibility
from app.repositories.models import CompanyRow
from app.repositories.types import BulkResult, CompanyUpsert, SeedCompany

BULK_MAX_ROWS = 1000
SEED_PAGE_MAX = 1000
_REFRESHABLE = ("legal_name", "trade_name", "city", "state")


async def _upsert(
    session: AsyncSession, rows: Sequence[CompanyUpsert], now: datetime
) -> list[tuple[UUID, bool]]:
    """Um `INSERT ... ON CONFLICT (cnpj) DO UPDATE`; devolve `(id, criado)` por linha."""
    if not rows:
        return []
    values = [
        {
            "id": uuid.uuid4(),
            "cnpj": r.cnpj,
            "cnpj_root": cnpj_root(r.cnpj),
            "is_head": cnpj_is_head(r.cnpj),
            "legal_name": r.legal_name,
            "trade_name": r.trade_name,
            "city": r.city,
            "state": r.state,
            "import_id": r.import_id,
            "created_at": now,
            "updated_at": now,
        }
        for r in rows
    ]
    base = insert(CompanyRow).values(values)
    table = CompanyRow.__table__
    # valor novo só se não for nulo nem vazio; senão o antigo fica
    refresh = {
        col: func.coalesce(func.nullif(base.excluded[col], ""), table.c[col])
        for col in _REFRESHABLE
    }
    upsert: Executable = base.on_conflict_do_update(
        index_elements=["cnpj"],
        set_={**refresh, "import_id": base.excluded.import_id, "updated_at": now},
    ).returning(CompanyRow.id, literal_column("xmax = 0").label("created"))
    result = await session.execute(upsert)
    return [(row.id, bool(row.created)) for row in result]


async def upsert_company(
    session: AsyncSession, data: CompanyUpsert, *, now: datetime
) -> tuple[UUID, bool]:
    """Grava a empresa por CNPJ; devolve `(id, criado)`."""
    ((company_id, created),) = await _upsert(session, [data], now)
    return company_id, created


async def bulk_upsert_companies(
    session: AsyncSession, rows: Sequence[CompanyUpsert], *, now: datetime
) -> BulkResult:
    """Mesma regra de `upsert_company`, em um comando; até 1.000 linhas sem CNPJ repetido."""
    if len(rows) > BULK_MAX_ROWS:
        raise ValueError(f"no máximo {BULK_MAX_ROWS} linhas por chamada")
    if len({r.cnpj for r in rows}) != len(rows):
        raise ValueError("CNPJ repetido na mesma chamada")
    outcome = await _upsert(session, rows, now)
    created = sum(1 for _, was_created in outcome if was_created)
    return BulkResult(created=created, updated=len(outcome) - created)


async def get_company(session: AsyncSession, company_id: UUID) -> CompanyRow | None:
    return (
        await session.execute(
            select(CompanyRow)
            .where(CompanyRow.id == company_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def get_company_by_cnpj(session: AsyncSession, cnpj: str) -> CompanyRow | None:
    return (
        await session.execute(
            select(CompanyRow)
            .where(CompanyRow.cnpj == cnpj)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def set_eligibility(
    session: AsyncSession, company_id: UUID, eligibility: Eligibility, *, now: datetime
) -> None:
    await session.execute(
        update(CompanyRow)
        .where(CompanyRow.id == company_id)
        .values(eligibility=eligibility, updated_at=now)
    )


async def set_domain_state(
    session: AsyncSession,
    company_id: UUID,
    state: CompanyDomainState,
    *,
    now: datetime,
    force: bool = False,
) -> bool:
    """Aplica o estado; `CONFIRMED` não muda para outro estado sem `force` (R34)."""
    guard = (
        CompanyRow.id == company_id
        if force
        else and_(
            CompanyRow.id == company_id,
            or_(
                CompanyRow.domain_state != CompanyDomainState.CONFIRMED,
                CompanyRow.domain_state == state,
            ),
        )
    )
    result = await session.execute(
        update(CompanyRow)
        .where(guard)
        .values(
            domain_state=state,
            domain_state_at=case(
                (CompanyRow.domain_state != state, now), else_=CompanyRow.domain_state_at
            ),
        )
        .returning(CompanyRow.id)
    )
    return result.scalar_one_or_none() is not None


async def mark_searched(session: AsyncSession, company_id: UUID, *, now: datetime) -> None:
    await session.execute(
        update(CompanyRow)
        .where(CompanyRow.id == company_id)
        .values(last_search_at=now, updated_at=now)
    )


async def list_companies_for_seeding(
    session: AsyncSession, import_id: UUID, *, after_cnpj: str | None, limit: int
) -> list[SeedCompany]:
    """Ordem `(cnpj_root, is_head DESC, cnpj)` por conjunto de chaves (A15)."""
    if not 1 <= limit <= SEED_PAGE_MAX:
        raise ValueError(f"limit deve estar entre 1 e {SEED_PAGE_MAX}")
    stmt = select(CompanyRow.id, CompanyRow.cnpj).where(CompanyRow.import_id == import_id)
    if after_cnpj is not None:
        root, head = cnpj_root(after_cnpj), cnpj_is_head(after_cnpj)
        stmt = stmt.where(
            or_(
                CompanyRow.cnpj_root > root,
                and_(
                    CompanyRow.cnpj_root == root, CompanyRow.is_head.is_(False) if head else false()
                ),
                and_(
                    CompanyRow.cnpj_root == root,
                    CompanyRow.is_head == head,
                    CompanyRow.cnpj > after_cnpj,
                ),
            )
        )
    stmt = stmt.order_by(CompanyRow.cnpj_root, CompanyRow.is_head.desc(), CompanyRow.cnpj).limit(
        limit
    )
    rows = (await session.execute(stmt)).all()
    return [SeedCompany(company_id=r.id, cnpj=r.cnpj) for r in rows]


async def count_companies(session: AsyncSession, import_id: UUID) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(CompanyRow)
                .where(CompanyRow.import_id == import_id)
            )
        ).scalar_one()
    )
