"""Rota de importação (spec 08, §5.2 bloco 2, R4)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from fastapi import APIRouter, Request
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.errors import ProblemFieldError, api_error, field_error
from app.api.route_class import ROUTE_IMPORTS
from app.api.schemas import ImportResponse, RejectedRowOut
from app.api.services import ApiServices
from app.api.uploads import count_limited, safe_upload_filename
from app.domain import constants
from app.domain.deps import Deps
from app.domain.enums import ImportKind, ImportStatus
from app.domain.models import ImportSummary
from app.repositories import imports as imports_repo

logger = logging.getLogger(__name__)

REPORT_MAX_ITEMS: Final = 1000
FORM_MAX_PARTS: Final = 10
MULTIPART: Final = "multipart/form-data"


def build_import_response(
    summary: ImportSummary, row: Any, *, registry_loaded: bool = False
) -> ImportResponse:
    """Monta `ImportResponse` do resumo da T1 e da linha de `imports` (R4 itens 4 e 6)."""
    gravados: list[Mapping[str, Any]] = list(row.rejected_report or [])
    itens = [
        RejectedRowOut(line=int(item["line"]), reason=str(item["reason"]))
        for item in gravados[:REPORT_MAX_ITEMS]
    ]
    truncated = len(gravados) > REPORT_MAX_ITEMS or summary.rejected_count > len(gravados)
    return ImportResponse(
        import_id=summary.import_id,
        kind=row.kind,
        status=row.status,
        filename=row.filename,
        sha256=row.sha256,
        row_count=summary.row_count,
        accepted_count=summary.accepted_count,
        rejected_count=summary.rejected_count,
        already_imported=summary.already_imported,
        rejected_report=itens,
        rejected_report_truncated=truncated,
        registry_loaded=registry_loaded,
        created_at=row.created_at,
    )


async def _carrega_cadastro(
    deps: Deps, services: ApiServices, import_id: UUID, upload: UploadFile
) -> bool:
    """Pós-importação (spec 08, R4 item 8). Falha não muda a importação: devolve False."""
    await upload.seek(0)
    try:
        resultado = await services.after_companies_import(
            deps, import_id=import_id, stream=upload.file
        )
    except Exception as exc:
        # exc_info: o JsonFormatter grava exc_type e, se for AppError, error_code; nunca a mensagem
        # nem o traceback, que podem trazer dado do arquivo.
        logger.warning(
            "import.post_import_failed", extra={"import_id": str(import_id)}, exc_info=exc
        )
        return False
    logger.info(
        "import.post_import",
        extra={"import_id": str(import_id), "registry_loaded": resultado.registry_loaded},
    )
    return resultado.registry_loaded


def _is_multipart(request: Request) -> bool:
    raw = request.headers.get("content-type", "")
    return raw.split(";", 1)[0].strip().lower() == MULTIPART


def _validation(errors: list[ProblemFieldError]) -> Exception:
    return api_error("API_VALIDATION_ERROR", field_errors=errors)


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post("/imports", name=ROUTE_IMPORTS, status_code=201)
    async def create_import(request: Request) -> ImportResponse:
        if not _is_multipart(request):
            raise api_error("API_UNSUPPORTED_MEDIA_TYPE")
        try:
            form = await request.form(max_files=FORM_MAX_PARTS, max_fields=FORM_MAX_PARTS)
        except StarletteHTTPException as exc:
            cause = exc.__cause__
            if isinstance(cause, Exception) and not isinstance(cause, StarletteHTTPException):
                raise cause from None
            if exc.status_code != 400:
                raise
            raise _validation(
                [field_error(["body"], "value_error", "Formulário inválido")]
            ) from None
        try:
            uploads = [v for v in form.getlist("file") if isinstance(v, UploadFile)]
            erros: list[ProblemFieldError] = []
            if len(uploads) != 1 or len(form.getlist("file")) != 1:
                erros.append(
                    field_error(["body", "file"], "value_error", "Envie exatamente um file")
                )
            kind = _parse_kind(form.get("kind"), form.getlist("kind"))
            if kind is None:
                erros.append(field_error(["body", "kind"], "enum", "kind inválido"))
            if erros or kind is None:
                raise _validation(erros)
            upload = uploads[0]
            await count_limited(upload.read, constants.MAX_UPLOAD_BYTES)
            await upload.seek(0)
            filename = safe_upload_filename(upload.filename)
            importer = (
                services.import_companies
                if kind is ImportKind.COMPANIES
                else services.import_review_decisions
            )
            summary = await importer(deps, stream=upload.file, filename=filename)
            async with deps.session_factory() as session:
                row = await imports_repo.get_import(session, summary.import_id)
            if row is None:
                raise api_error("API_INTERNAL_ERROR")
            registry_loaded = False
            if kind is ImportKind.COMPANIES and row.status is ImportStatus.COMPLETED:
                registry_loaded = await _carrega_cadastro(deps, services, summary.import_id, upload)
            response = build_import_response(summary, row, registry_loaded=registry_loaded)
        finally:
            await form.close()
        logger.info(
            "import.uploaded",
            extra={
                "import_id": str(response.import_id),
                "kind": response.kind.value,
                "row_count": response.row_count,
                "accepted_count": response.accepted_count,
                "rejected_count": response.rejected_count,
                "already_imported": response.already_imported,
            },
        )
        return response


def _parse_kind(value: object, all_values: list[Any]) -> ImportKind | None:
    if len(all_values) != 1 or not isinstance(value, str):
        return None
    try:
        return ImportKind(value.strip())
    except ValueError:
        return None
