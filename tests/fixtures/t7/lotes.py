"""Criação de lotes, jobs e itens para os cenários da T7 (spec 07 §9).

Funções async que recebem a sessão: servem com e sem commit real. Não usam `make_company`,
cuja sessão não dá commit e ficaria invisível aos cenários `@lento`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ImportKind, JobItemStatus, JobStatus, Step
from app.domain.models import JobOptions
from app.repositories import companies, imports, job_items, jobs
from app.repositories.models import CompanyRow, JobItemRow, JobRow
from app.repositories.types import CompanyUpsert, JobCreate
from tests.fixtures.cnpj import CnpjFactory

_CHUNK = 1000


async def _novo_import(session: AsyncSession, now: datetime) -> UUID:
    import_id, _ = await imports.create_import(
        session,
        kind=ImportKind.COMPANIES,
        filename="t7.csv",
        sha256=uuid.uuid4().hex * 2,
        now=now,
    )
    return import_id


async def _grava_empresas(
    session: AsyncSession, import_id: UUID, cnpjs: list[str], now: datetime
) -> list[tuple[UUID, str]]:
    for i in range(0, len(cnpjs), _CHUNK):
        rows = [
            CompanyUpsert(cnpj=c, import_id=import_id, legal_name="Empresa Ltda")
            for c in cnpjs[i : i + _CHUNK]
        ]
        await companies.bulk_upsert_companies(session, rows, now=now)
    found = (
        await session.execute(
            select(CompanyRow.id, CompanyRow.cnpj).where(CompanyRow.cnpj.in_(cnpjs))
        )
    ).all()
    por_cnpj = {cnpj: cid for cid, cnpj in found}
    return [(por_cnpj[c], c) for c in cnpjs]


async def cria_lote(
    session: AsyncSession, cnpj_factory: CnpjFactory, n: int, *, now: datetime
) -> tuple[UUID, list[tuple[UUID, str]]]:
    """Importação com `n` empresas de raízes distintas: `(import_id, [(company_id, cnpj)])`."""
    import_id = await _novo_import(session, now)
    cnpjs = [cnpj_factory.numeric() for _ in range(n)]
    return import_id, await _grava_empresas(session, import_id, cnpjs, now)


async def cria_raiz(
    session: AsyncSession,
    cnpj_factory: CnpjFactory,
    import_id: UUID,
    *,
    filiais: int,
    com_matriz: bool = True,
    now: datetime,
) -> list[tuple[UUID, str]]:
    """Empresas de uma mesma raiz: a matriz (se pedida) e `filiais` filiais."""
    matriz = cnpj_factory.numeric()
    root = matriz[:8]
    cnpjs = [matriz] if com_matriz else []
    cnpjs += [cnpj_factory.numeric(root=root, order=f"{i:04d}") for i in range(2, 2 + filiais)]
    return await _grava_empresas(session, import_id, cnpjs, now)


async def cria_job(
    session: AsyncSession,
    import_id: UUID,
    *,
    options: JobOptions | None = None,
    budget: str = "10",
    status: JobStatus = JobStatus.RUNNING,
    max_companies: int | None = None,
    seeded: bool = False,
    now: datetime,
) -> UUID:
    job_id, _ = await jobs.create_job(
        session,
        JobCreate(
            import_id=import_id,
            options=options if options is not None else JobOptions(),
            budget_usd=Decimal(budget),
            max_companies=max_companies,
        ),
        now=now,
    )
    values: dict[str, object] = {"status": status}
    if status is not JobStatus.QUEUED:
        values["started_at"] = now
    if seeded:
        values["seeded_at"] = now
    await session.execute(update(JobRow).where(JobRow.id == job_id).values(**values))
    return job_id


async def poe_itens(
    session: AsyncSession,
    job_id: UUID,
    company_ids: list[UUID],
    step: Step,
    *,
    status: JobItemStatus = JobItemStatus.PENDING,
    attempt_count: int = 0,
    locked_until: datetime | None = None,
    next_retry_at: datetime | None = None,
    now: datetime,
) -> None:
    """`enqueue_items` mais um UPDATE direto do estado dos itens."""
    await job_items.enqueue_items(session, job_id, company_ids, step, now=now)
    await session.execute(
        update(JobItemRow)
        .where(
            JobItemRow.job_id == job_id,
            JobItemRow.step == step,
            JobItemRow.company_id.in_(company_ids),
        )
        .values(
            status=status,
            attempt_count=attempt_count,
            locked_until=locked_until,
            next_retry_at=next_retry_at,
        )
    )
