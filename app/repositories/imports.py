"""Repositório de importações (spec 00 §5.7, `imports.py`; R31)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import REJECTED_REPORT_MAX_ENTRIES
from app.domain.enums import ImportKind, ImportStatus
from app.repositories.models import ImportRow

_ERROR_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")  # spec §5.1.3, item 1


async def create_import(
    session: AsyncSession, *, kind: ImportKind, filename: str, sha256: str, now: datetime
) -> tuple[UUID, bool]:
    """Cria a importação ou devolve a existente para `(kind, sha256)`: `(id, criado)`."""
    stmt = (
        insert(ImportRow)
        .values(
            id=uuid.uuid4(),
            kind=kind,
            filename=filename,
            sha256=sha256,
            status=ImportStatus.PROCESSING,
            row_count=0,
            accepted_count=0,
            rejected_count=0,
            rejected_report=[],
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["kind", "sha256"])
        .returning(ImportRow.id)
    )
    created_id = (await session.execute(stmt)).scalar_one_or_none()
    if created_id is not None:
        return created_id, True
    existing = await get_import_by_sha256(session, kind=kind, sha256=sha256)
    if existing is None:  # linha apagada entre o INSERT e o SELECT: não deveria ocorrer
        raise RuntimeError("importação sumiu após conflito")
    return existing.id, False


async def reopen_import(session: AsyncSession, import_id: UUID, *, filename: str) -> None:
    """Volta a importação a PROCESSING, zerando contagens e relatório; `created_at` fica."""
    await session.execute(
        update(ImportRow)
        .where(ImportRow.id == import_id)
        .values(
            status=ImportStatus.PROCESSING,
            filename=filename,
            row_count=0,
            accepted_count=0,
            rejected_count=0,
            rejected_report=[],
        )
    )


def _validated_report(report: Sequence[Mapping[str, int | str]]) -> list[dict[str, int | str]]:
    clean: list[dict[str, int | str]] = []
    for entry in report[:REJECTED_REPORT_MAX_ENTRIES]:
        if set(entry) != {"line", "reason"}:
            raise ValueError("entrada do relatório deve ter só `line` e `reason`")
        line, reason = entry["line"], entry["reason"]
        if not isinstance(line, int) or isinstance(line, bool) or line < 0:
            raise ValueError("`line` deve ser inteiro não negativo")
        if not isinstance(reason, str) or not _ERROR_CODE_RE.fullmatch(reason):
            raise ValueError("`reason` fora do padrão de error_code")
        clean.append({"line": line, "reason": reason})
    return clean


async def finish_import(
    session: AsyncSession,
    import_id: UUID,
    *,
    status: ImportStatus,
    row_count: int,
    accepted_count: int,
    rejected_count: int,
    rejected_report: Sequence[Mapping[str, int | str]],
) -> None:
    """Grava o resultado; o relatório é truncado em `REJECTED_REPORT_MAX_ENTRIES`."""
    clean = _validated_report(rejected_report)
    await session.execute(
        update(ImportRow)
        .where(ImportRow.id == import_id)
        .values(
            status=status,
            row_count=row_count,
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            rejected_report=clean,
        )
    )


async def get_import(session: AsyncSession, import_id: UUID) -> ImportRow | None:
    return (
        await session.execute(
            select(ImportRow)
            .where(ImportRow.id == import_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def get_import_by_sha256(
    session: AsyncSession, *, kind: ImportKind, sha256: str
) -> ImportRow | None:
    return (
        await session.execute(
            select(ImportRow)
            .where(ImportRow.kind == kind, ImportRow.sha256 == sha256)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
