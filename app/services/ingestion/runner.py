"""Runner da importação (interno da T1; spec 01 §5).

T1-15: registro da importação, idempotência (R13) e defeito de cabeçalho (R15).
T1-16: laço de lotes (R14), empresas, conclusão, log e defeito no meio do arquivo (R15).
T1-17: contatos, supressão e vínculos (R7 a R10).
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

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import is_free_email_domain
from app.domain.deps import Deps
from app.domain.enums import ContactOrigin, ContactType, ImportKind, ImportStatus
from app.domain.models import ImportSummary
from app.repositories.companies import bulk_upsert_companies
from app.repositories.company_domains import propose_link
from app.repositories.contacts import upsert_contact
from app.repositories.domains import get_or_create_domain
from app.repositories.imports import create_import, finish_import, get_import, reopen_import
from app.repositories.models import CompanyRow
from app.repositories.types import CompanyUpsert, ContactUpsert, LinkProposal
from app.services.ingestion.companies import (
    BatchPlan,
    drop_suppressed,
    plan_batch,
    plan_radarlead_batch,
)
from app.services.ingestion.errors import ImportFileError
from app.services.ingestion.radarlead import to_generic_row
from app.services.ingestion.reader import CsvSource, iter_batches, open_companies_csv
from app.services.ingestion.report import ImportReport, file_error

logger = logging.getLogger(__name__)

_BLOCK = 1024 * 1024
_ACCEPTED = "import.rows_accepted"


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


async def _fail(
    deps: Deps,
    import_id: UUID,
    error: ImportFileError,
    *,
    accepted: int = 0,
    rejected: int = 0,
) -> None:
    """Grava FAILED em transação própria, confirmada antes de a exceção subir."""
    async with deps.session_factory() as session, session.begin():
        await finish_import(
            session,
            import_id,
            status=ImportStatus.FAILED,
            row_count=accepted + rejected,
            accepted_count=accepted,
            rejected_count=rejected,
            rejected_report=file_error(error.code),
        )


def _ms(deps: Deps, started: float) -> int:
    return int((deps.clock.monotonic() - started) * 1000)


def _log_failed(deps: Deps, import_id: UUID, started: float, error: ImportFileError) -> None:
    logger.error(
        "import.failed",
        extra={
            "import_id": str(import_id),
            "kind": ImportKind.COMPANIES.value,
            "duration_ms": _ms(deps, started),
        },
        exc_info=error,
    )


def _absorb(report: ImportReport, plan: BatchPlan) -> None:
    for line, reason in plan.rejections:
        report.reject(line, reason)
    for code, n in plan.warnings.items():
        report.warn(code, n)
    report.count("import.cpf_removed", plan.cpf_removed)
    report.count("import.contacts_suppressed", plan.contacts_suppressed)
    for state, n in plan.lead_states.items():
        report.count(f"import.lead_state.{state}", n)


async def _store_batch(deps: Deps, import_id: UUID, plan: BatchPlan, report: ImportReport) -> None:
    """Uma transação por lote; sem empresa no plano não há o que gravar."""
    if not plan.companies:
        return
    rows = [
        CompanyUpsert(
            cnpj=c.cnpj,
            import_id=import_id,
            legal_name=c.legal_name,
            trade_name=c.trade_name,
            city=c.city,
            state=c.state,
        )
        for c in plan.companies
    ]
    async with deps.session_factory() as session, session.begin():
        result = await bulk_upsert_companies(session, rows, now=deps.clock.now())
        await _store_contacts(deps, session, plan, report)
    report.count("import.companies_created", result.created)
    report.count("import.companies_updated", result.updated)


async def _store_contacts(
    deps: Deps, session: AsyncSession, plan: BatchPlan, report: ImportReport
) -> None:
    """R8 a R10: contatos e vínculos do lote, na mesma transação das empresas."""
    if not plan.contacts and not plan.links:
        return
    cnpjs = {c.cnpj for c in plan.contacts} | {link.cnpj for link in plan.links}
    found = await session.execute(
        select(CompanyRow.cnpj, CompanyRow.id).where(CompanyRow.cnpj.in_(cnpjs))
    )
    ids = {row[0]: row[1] for row in found}
    now = deps.clock.now()
    refused: set[tuple[str, ContactType, str]] = set()
    for contact in plan.contacts:
        saved = await upsert_contact(
            session,
            ContactUpsert(
                type=contact.type,
                normalized_value=contact.value,
                origin=contact.origin,
                company_id=ids[contact.cnpj],
            ),
            pepper=deps.settings.pepper,
            now=now,
        )
        if saved is None:
            refused.add((contact.cnpj, contact.type, contact.value))
            report.count("import.contacts_suppressed")
        else:
            report.count("import.contacts_created")
            if contact.origin == ContactOrigin.REGISTRY:
                report.count("import.contacts_registry")
    for link in plan.links:
        if link.from_contact is not None and (link.cnpj, *link.from_contact) in refused:
            continue
        domain = await get_or_create_domain(session, link.fqdn)
        await propose_link(
            session,
            LinkProposal(
                company_id=ids[link.cnpj], domain_id=domain.id, kind=link.kind, source=link.source
            ),
            now=now,
        )
        report.count("import.domain_links_proposed")


async def _process(
    deps: Deps,
    import_id: UUID,
    source: CsvSource,
    is_free_domain: Callable[[str], bool],
    report: ImportReport,
) -> None:
    """Laço de lotes. Soma as aceitas em `import.rows_accepted` do relatório."""
    seen: set[str] = set()
    batches = iter_batches(source)
    batch_no = 0
    try:
        while (batch := await asyncio.to_thread(next, batches, None)) is not None:
            batch_no += 1
            if source.fmt == "radarlead":
                plan = plan_radarlead_batch(
                    [to_generic_row(r) for r in batch],
                    seen_cnpjs=seen,
                    is_free_domain=is_free_domain,
                )
            else:
                plan = plan_batch(batch, seen_cnpjs=seen, is_free_domain=is_free_domain)
            if plan.contacts:
                suppressed = await deps.suppression.filter_suppressed(
                    [(c.type, c.value) for c in plan.contacts]
                )
                plan = drop_suppressed(plan, suppressed)
            _absorb(report, plan)
            await _store_batch(deps, import_id, plan, report)
            report.count(_ACCEPTED, len(plan.companies))
            logger.info(
                "import.batch",
                extra={
                    "import_id": str(import_id),
                    "kind": ImportKind.COMPANIES.value,
                    "format": source.fmt,
                    "batch": batch_no,
                    "rows": len(batch),
                },
            )
    finally:
        close = getattr(batches, "close", None)
        if close is not None:
            close()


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
        source: CsvSource | None = None
        try:
            source = await asyncio.to_thread(open_companies_csv, path)
        except ImportFileError as exc:
            defect = exc
        import_id, previous = await _register(
            deps, kind=ImportKind.COMPANIES, name=name, sha256=sha256, failed=defect is not None
        )
        if previous is not None:
            return previous
        if defect is not None:
            await _fail(deps, import_id, defect)
            _log_failed(deps, import_id, started, defect)
            raise defect
        if source is None:  # inalcançável: sem defeito há sempre fonte
            raise NotImplementedError("T1: run_companies_import")
        logger.info(
            "import.started",
            extra={
                "import_id": str(import_id),
                "kind": ImportKind.COMPANIES.value,
                "format": source.fmt,
            },
        )
        report = ImportReport()
        report.count("import.unknown_columns", source.unknown_columns)
        try:
            await _process(deps, import_id, source, is_free_domain, report)
        except ImportFileError as exc:
            done = report.counters().get(_ACCEPTED, 0)
            await _fail(deps, import_id, exc, accepted=done, rejected=report.rejected_count)
            _log_failed(deps, import_id, started, exc)
            raise
        accepted = report.counters().get(_ACCEPTED, 0)
        rejected = report.rejected_count
        report.count("import.rows_rejected", rejected)
        async with deps.session_factory() as session, session.begin():
            await finish_import(
                session,
                import_id,
                status=ImportStatus.COMPLETED,
                row_count=accepted + rejected,
                accepted_count=accepted,
                rejected_count=rejected,
                rejected_report=report.entries(),
            )
        logger.info(
            "import.completed",
            extra={
                "import_id": str(import_id),
                "kind": ImportKind.COMPANIES.value,
                "format": source.fmt,
                "counters": report.counters(),
                "duration_ms": _ms(deps, started),
            },
        )
        return ImportSummary(
            import_id=import_id,
            row_count=accepted + rejected,
            accepted_count=accepted,
            rejected_count=rejected,
        )
    finally:
        path.unlink(missing_ok=True)


async def run_review_import(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    raise NotImplementedError("T1: run_review_import")
