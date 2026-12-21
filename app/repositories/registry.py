"""Repositório do cadastro da Receita (spec 00 §5.7, `registry.py`; R16, R15)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import EmailDomainKind
from app.repositories.models import RegistryRecordRow
from app.repositories.types import RegistryRecordUpsert

BULK_MAX_ROWS = 1000
_COLUMNS = (
    "status",
    "status_date",
    "is_head",
    "legal_nature_code",
    "cnae_main",
    "email_domain",
    "email_domain_kind",
    "snapshot",
)


async def bulk_upsert_registry_records(
    session: AsyncSession, rows: Sequence[RegistryRecordUpsert], *, now: datetime
) -> int:
    """Grava até 1.000 linhas; snapshot mais antigo não sobrescreve; devolve as gravadas."""
    if len(rows) > BULK_MAX_ROWS:
        raise ValueError(f"no máximo {BULK_MAX_ROWS} linhas por chamada")
    if not rows:
        return 0
    values = [
        {
            "cnpj": r.cnpj,
            "status": r.status,
            "status_date": r.status_date,
            "is_head": r.is_head,
            "legal_nature_code": r.legal_nature_code,
            "cnae_main": r.cnae_main,
            "email_domain": r.email_domain,
            "email_domain_kind": r.email_domain_kind,
            "snapshot": r.snapshot,
            "loaded_at": now,
        }
        for r in rows
    ]
    base = insert(RegistryRecordRow).values(values)
    table = RegistryRecordRow.__table__
    stmt = base.on_conflict_do_update(
        index_elements=["cnpj"],
        set_={col: base.excluded[col] for col in (*_COLUMNS, "loaded_at")},
        where=base.excluded.snapshot >= table.c.snapshot,
    ).returning(RegistryRecordRow.cnpj)
    return len((await session.execute(stmt)).all())


async def set_email_domain_stats(
    session: AsyncSession, *, email_domain: str, root_count: int, kind: EmailDomainKind
) -> int:
    """Atualiza contagem e tipo de todas as linhas com o domínio; devolve quantas."""
    result = await session.execute(
        update(RegistryRecordRow)
        .where(RegistryRecordRow.email_domain == email_domain)
        .values(email_domain_root_count=root_count, email_domain_kind=kind)
        .returning(RegistryRecordRow.cnpj)
    )
    return len(result.all())


async def get_registry_record(session: AsyncSession, cnpj: str) -> RegistryRecordRow | None:
    return (
        await session.execute(
            select(RegistryRecordRow)
            .where(RegistryRecordRow.cnpj == cnpj)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
