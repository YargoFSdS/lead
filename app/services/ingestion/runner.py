"""Runner da importação (interno da T1; spec 01 §5).

T1-15: registro da importação, idempotência (R13) e defeito de cabeçalho (R15). O laço de lotes
fica para as próximas tarefas; depois do cabeçalho válido o corpo ainda é um stub.
Nunca se loga valor de célula; o log do defeito leva só o código (via `exc_info`).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.core.normalize import is_free_email_domain
from app.domain.deps import Deps
from app.domain.enums import ImportKind, ImportStatus
from app.domain.models import ImportSummary
from app.repositories.imports import create_import, finish_import, get_import, reopen_import
from app.services.ingestion.errors import ImportFileError
from app.services.ingestion.reader import open_companies_csv
from app.services.ingestion.report import file_error

logger = logging.getLogger(__name__)

_BLOCK = 1024 * 1024


def _spool(stream: BinaryIO) -> tuple[Path, str]:
    """Copia o fluxo para um único temporário (0600), calculando o SHA-256 na mesma passada."""
    digest = hashlib.sha256()
    fd, name = tempfile.mkstemp(prefix="import-", suffix=".csv")
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as out:
            while block := stream.read(_BLOCK):
                digest.update(block)
                out.write(block)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, digest.hexdigest()


async def _register(
    deps: Deps, *, kind: ImportKind, name: str, sha256: str, failed: bool
) -> tuple[UUID, ImportSummary | None]:
    """Transação 1: cria ou reabre o registro. Devolve o resumo se já estava COMPLETED."""
    async with deps.session_factory() as session, session.begin():
        import_id, created = await create_import(
            session, kind=kind, filename=name, sha256=sha256, now=deps.clock.now()
        )
        if not created:
            row = await get_import(session, import_id)
            if row is not None and not failed and row.status == ImportStatus.COMPLETED:
                return import_id, ImportSummary(
                    import_id=import_id,
                    row_count=row.row_count,
                    accepted_count=row.accepted_count,
                    rejected_count=row.rejected_count,
                    already_imported=True,
                )
            await reopen_import(session, import_id, filename=name)
    return import_id, None


async def _fail_header(deps: Deps, import_id: UUID, error: ImportFileError) -> None:
    async with deps.session_factory() as session, session.begin():
        await finish_import(
            session,
            import_id,
            status=ImportStatus.FAILED,
            row_count=0,
            accepted_count=0,
            rejected_count=0,
            rejected_report=file_error(error.code),
        )


async def run_companies_import(
    deps: Deps,
    *,
    stream: BinaryIO,
    filename: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> ImportSummary:
    started = deps.clock.monotonic()
    name = Path(filename).name
    path, sha256 = await asyncio.to_thread(_spool, stream)
    try:
        defect: ImportFileError | None = None
        try:
            await asyncio.to_thread(open_companies_csv, path)  # T1-16 passa a usar a fonte
        except ImportFileError as exc:
            defect = exc
        import_id, previous = await _register(
            deps, kind=ImportKind.COMPANIES, name=name, sha256=sha256, failed=defect is not None
        )
        if previous is not None:
            return previous
        if defect is not None:
            await _fail_header(deps, import_id, defect)
            logger.error(
                "import.failed",
                extra={
                    "import_id": str(import_id),
                    "kind": ImportKind.COMPANIES.value,
                    "duration_ms": int((deps.clock.monotonic() - started) * 1000),
                },
                exc_info=defect,
            )
            raise defect
        raise NotImplementedError("T1: run_companies_import")
    finally:
        path.unlink(missing_ok=True)


async def run_review_import(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    raise NotImplementedError("T1: run_review_import")
