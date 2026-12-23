"""Funções de outras trilhas que a API chama (spec 08, §5.1).

Os testes trocam estes campos por dublês; em produção valem os caminhos fixos da spec 00.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.api.post_import import PostImportResult, after_companies_import
from app.domain.models import ContactScoreInput, ImportSummary, JobEstimate
from app.services.ingestion.importer import import_companies, import_review_decisions
from app.services.scoring.score import score_contact
from app.worker.estimate import estimate_job
from app.worker.job_state import cancel_job


@dataclass(frozen=True)
class ApiServices:
    import_companies: Callable[..., Awaitable[ImportSummary]] = import_companies  # T1
    import_review_decisions: Callable[..., Awaitable[ImportSummary]] = import_review_decisions  # T1
    estimate_job: Callable[..., Awaitable[JobEstimate]] = estimate_job  # T7
    cancel_job: Callable[..., Awaitable[bool]] = cancel_job  # já implementado (worker)
    score_contact: Callable[[ContactScoreInput], int] = score_contact  # T5
    after_companies_import: Callable[..., Awaitable[PostImportResult]] = (
        after_companies_import  # R4 item 8
    )
