"""Rotas de jobs (spec 08, §5.2 blocos 3 a 5). `POST /jobs` na T8-33; o resto na T8-34."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Protocol
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response

from app.api import queries
from app.api.errors import api_error
from app.api.idempotency import Replay, decide, fingerprint, validate_idempotency_key
from app.api.schemas import (
    EstimatedCost,
    JobAcceptedResponse,
    JobCancelResponse,
    JobCreateRequest,
    JobEstimateResponse,
    JobOptionsIn,
    JobStatusResponse,
)
from app.api.services import ApiServices
from app.core.errors import TariffNotFoundError
from app.core.logging import get_logger
from app.domain.deps import Deps
from app.domain.enums import ImportKind, ImportStatus, JobStatus
from app.domain.models import JobEstimate, JobOptions
from app.repositories import imports as imports_repo
from app.repositories import jobs as jobs_repo
from app.repositories.types import JobCreate

logger = get_logger(__name__)


class _JobLike(Protocol):
    id: UUID
    status: JobStatus
    import_id: UUID
    max_companies: int | None
    budget_usd: Decimal
    options: dict[str, Any]
    created_at: Any


def accepted_response(job: _JobLike) -> JobAcceptedResponse:
    """Resposta 202 a partir da linha do job (o orçamento sai com 2 casas pelo schema)."""
    return JobAcceptedResponse(
        job_id=job.id,
        status=job.status,
        import_id=job.import_id,
        max_companies=job.max_companies,
        budget_usd=job.budget_usd,
        options=JobOptionsIn(**job.options),
        created_at=job.created_at,
    )


def estimate_response(estimate: JobEstimate) -> JobEstimateResponse:
    costs = estimate.estimated_cost_usd
    return JobEstimateResponse(
        companies=estimate.companies,
        by_step=dict(estimate.by_step),
        estimated_cost_usd=EstimatedCost(
            search=costs["search"],
            llm=costs["llm"],
            email_verification=costs["email_verification"],
            total=costs["total"],
        ),
        assumptions=list(estimate.assumptions),
    )


def status_response(data: queries.JobStatusData) -> JobStatusResponse:
    """Resposta 200 de `GET /jobs/{job_id}` (R8): valores do job como estão, sem transformação."""
    job = data.job
    return JobStatusResponse(
        job_id=job.id,
        import_id=job.import_id,
        status=job.status,
        options=JobOptionsIn(**job.options),
        max_companies=job.max_companies,
        budget_usd=job.budget_usd,
        reserved_usd=job.reserved_usd,
        spent_usd=job.spent_usd,
        progress=data.progress,
        counters=dict(job.counters),
        cost_by_provider=list(data.costs),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _options_of(body: JobCreateRequest) -> JobOptions:
    return JobOptions(
        search_enabled=body.options.search_enabled,
        llm_enabled=body.options.llm_enabled,
        email_verification_enabled=body.options.email_verification_enabled,
    )


async def _check_import(deps: Deps, import_id: UUID) -> None:
    async with deps.session_factory() as session:
        row = await imports_repo.get_import(session, import_id)
    if row is None:
        raise api_error("API_IMPORT_NOT_FOUND")
    if row.kind != ImportKind.COMPANIES or row.status != ImportStatus.COMPLETED:
        raise api_error("API_IMPORT_NOT_READY")


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post(
        "/jobs",
        name="create_job",
        status_code=202,
        response_model=JobAcceptedResponse | JobEstimateResponse,
    )
    async def create_job(
        body: JobCreateRequest,
        request: Request,
        response: Response,
        idempotency_key: Annotated[str | None, Header()] = None,
    ) -> JobAcceptedResponse | JobEstimateResponse:
        options = _options_of(body)
        if body.estimate_only:
            await _check_import(deps, body.import_id)
            try:
                estimate = await services.estimate_job(
                    deps,
                    import_id=body.import_id,
                    max_companies=body.max_companies,
                    options=options,
                )
            except TariffNotFoundError:
                raise api_error("API_ESTIMATE_UNAVAILABLE") from None
            response.status_code = 200
            logger.info(
                "job.estimated",
                extra={"import_id": str(body.import_id), "companies": estimate.companies},
            )
            return estimate_response(estimate)

        key = validate_idempotency_key(idempotency_key)
        await _check_import(deps, body.import_id)
        budget = (
            body.budget_usd if body.budget_usd is not None else deps.settings.job_default_budget_usd
        )
        async with deps.session_factory() as session, session.begin():
            job_id, created = await jobs_repo.create_job(
                session,
                JobCreate(
                    import_id=body.import_id,
                    options=options,
                    budget_usd=budget,
                    max_companies=body.max_companies,
                    idempotency_key=key,
                ),
                now=deps.clock.now(),
            )
            row = await jobs_repo.get_job(session, job_id)
            if row is None:  # a linha existe: acabou de ser criada ou lida pela chave
                raise RuntimeError("job sumiu após create_job")
            requested = fingerprint(
                body.import_id,
                body.max_companies,
                budget,
                search=options.search_enabled,
                llm=options.llm_enabled,
                email=options.email_verification_enabled,
            )
            existing = fingerprint(
                row.import_id,
                row.max_companies,
                row.budget_usd,
                search=bool(row.options.get("search_enabled", False)),
                llm=bool(row.options.get("llm_enabled", False)),
                email=bool(row.options.get("email_verification_enabled", False)),
            )
            decision = decide(created, requested, existing)
            if decision is Replay.CONFLICT:
                raise api_error("API_IDEMPOTENCY_KEY_CONFLICT")
            result = accepted_response(row)
        response.headers["Location"] = f"{request.url.path}/{job_id}"
        if decision is Replay.REPLAY:
            response.headers["Idempotent-Replay"] = "true"
            logger.info("job.replayed", extra={"job_id": str(job_id)})
        else:
            logger.info(
                "job.created",
                extra={"job_id": str(job_id), "import_id": str(body.import_id)},
            )
        return result

    @router.get("/jobs/{job_id}", name="get_job", response_model=JobStatusResponse)
    async def get_job(job_id: UUID) -> JobStatusResponse:
        async with deps.session_factory() as session:
            data = await queries.load_job_status(session, job_id)
        if data is None:
            raise api_error("API_JOB_NOT_FOUND")
        return status_response(data)

    @router.post("/jobs/{job_id}/cancel", name="cancel_job", response_model=JobCancelResponse)
    async def cancel_job(job_id: UUID) -> JobCancelResponse:
        if await services.cancel_job(deps, job_id):
            logger.info("job.cancelled", extra={"job_id": str(job_id)})
            return JobCancelResponse(job_id=job_id, status=JobStatus.CANCELLED)
        # Recusado: a cancelação só sai de QUEUED, RUNNING e PAUSED_BUDGET; ver o estado atual.
        async with deps.session_factory() as session:
            row = await jobs_repo.get_job(session, job_id)
        if row is None:
            raise api_error("API_JOB_NOT_FOUND")
        if row.status is not JobStatus.CANCELLED:
            raise api_error("API_JOB_NOT_CANCELLABLE")
        return JobCancelResponse(job_id=job_id, status=JobStatus.CANCELLED)
