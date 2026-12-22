"""Rota de exportação (spec 08, §5.2 bloco 6; R12 a R14, R19)."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.errors import api_error
from app.api.route_class import resolve_request_id
from app.api.schemas import ExportKind, ExportRequest
from app.api.services import ApiServices
from app.domain.constants import EXPORT_PAGE_SIZE
from app.domain.deps import Deps
from app.repositories.imports import get_import
from app.services.export.columns import CONTACT_EXPORT_COLUMNS
from app.services.export.contacts import ContactExportFilters, ExportStats, iter_contact_rows
from app.services.export.csv_stream import encode_csv
from app.services.review.columns import REVIEW_QUEUE_COLUMNS
from app.services.review.queue import iter_review_queue

logger = logging.getLogger(__name__)


def _frozen[T](values: list[T] | None) -> frozenset[T] | None:
    return None if values is None else frozenset(values)


def to_filters(body: ExportRequest) -> ContactExportFilters:
    return ContactExportFilters(
        import_id=body.import_id,
        types=_frozen(body.types),
        departments=_frozen(body.departments),
        min_score=body.min_score,
        include_invalid=body.include_invalid,
        origins=_frozen(body.origins),
        include_personal=body.include_personal,
    )


def _review_queue_response(deps: Deps, request_id: str, body: ExportRequest) -> StreamingResponse:
    """Ramo `REVIEW_QUEUE` de `POST /exports` (R20): mesmos logs `export.*` da exportação."""
    stats = ExportStats()
    started_at = deps.clock.now()
    filename = f"review-queue-{started_at.strftime('%Y%m%dT%H%M%SZ')}.csv"

    async def rows() -> AsyncIterator[tuple[str, ...]]:
        start = time.perf_counter()
        logger.info(
            "export.started",
            extra={
                "request_id": request_id,
                "kind": body.kind.value,
                "filters": body.model_dump(mode="json", exclude={"kind"}),
            },
        )
        try:
            async for row in iter_review_queue(
                deps.session_factory,
                import_id=body.import_id,
                page_size=EXPORT_PAGE_SIZE,
                suppression=deps.suppression,
            ):
                stats.rows += 1
                yield row
        except BaseException as exc:
            logger.error(
                "export.failed",
                extra={
                    "request_id": request_id,
                    "kind": body.kind.value,
                    "rows": stats.rows,
                    "error": type(exc).__name__,
                },
            )
            raise
        logger.info(
            "export.completed",
            extra={
                "request_id": request_id,
                "kind": body.kind.value,
                "rows": stats.rows,
                "excluded": dict(stats.excluded),
                "duration_ms": round((time.perf_counter() - start) * 1000, 3),
            },
        )

    return StreamingResponse(
        encode_csv(REVIEW_QUEUE_COLUMNS, rows()),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post("/exports", name="create_export")
    async def create_export(body: ExportRequest, request: Request) -> StreamingResponse:
        request_id = getattr(request.state, "request_id", None) or resolve_request_id(
            request.headers.get("x-request-id")
        )
        if body.import_id is not None:
            async with deps.session_factory() as session, session.begin():
                found = await get_import(session, body.import_id)
            if found is None:
                raise api_error("API_IMPORT_NOT_FOUND")
        if body.kind is ExportKind.REVIEW_QUEUE:
            return _review_queue_response(deps, request_id, body)
        filters = to_filters(body)
        stats = ExportStats()
        started_at = deps.clock.now()
        filename = f"contacts-{started_at.strftime('%Y%m%dT%H%M%SZ')}.csv"

        async def rows() -> AsyncIterator[tuple[str, ...]]:
            start = time.perf_counter()
            logger.info(
                "export.started",
                extra={
                    "request_id": request_id,
                    "kind": body.kind.value,
                    "filters": body.model_dump(mode="json", exclude={"kind"}),
                },
            )
            try:
                async for row in iter_contact_rows(
                    deps.session_factory,
                    deps.suppression,
                    services.score_contact,
                    deps.clock,
                    filters,
                    stats,
                    page_size=EXPORT_PAGE_SIZE,
                ):
                    yield row
            except BaseException as exc:
                logger.error(
                    "export.failed",
                    extra={
                        "request_id": request_id,
                        "kind": body.kind.value,
                        "rows": stats.rows,
                        "error": type(exc).__name__,
                    },
                )
                raise
            logger.info(
                "export.completed",
                extra={
                    "request_id": request_id,
                    "kind": body.kind.value,
                    "rows": stats.rows,
                    "excluded": dict(stats.excluded),
                    "duration_ms": round((time.perf_counter() - start) * 1000, 3),
                },
            )

        return StreamingResponse(
            encode_csv(CONTACT_EXPORT_COLUMNS, rows()),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )
