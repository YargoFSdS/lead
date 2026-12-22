"""Estado do job (spec 00 §5.9)."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

from app.domain.deps import Deps
from app.domain.enums import JobStatus
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo

_CANCELLABLE = frozenset({JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED_BUDGET})


async def cancel_job(deps: Deps, job_id: UUID) -> bool:
    """Cancela o job e seus itens abertos numa transação (R30); `False` se não houve mudança."""
    now = deps.clock.now()
    async with deps.session_factory() as session:
        changed = await jobs_repo.set_job_status(
            session, job_id, JobStatus.CANCELLED, now=now, expected=_CANCELLABLE
        )
        if changed:
            await items_repo.cancel_open_items(session, job_id, now=now)
        await session.commit()
    return changed


ALLOWED_TRANSITIONS: Mapping[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED}),
    JobStatus.RUNNING: frozenset(
        {
            JobStatus.PAUSED_BUDGET,
            JobStatus.COMPLETED,
            JobStatus.COMPLETED_WITH_ERRORS,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        }
    ),
    JobStatus.PAUSED_BUDGET: frozenset({JobStatus.CANCELLED, JobStatus.FAILED}),
    JobStatus.COMPLETED: frozenset(),
    JobStatus.COMPLETED_WITH_ERRORS: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}


def can_transition(current: JobStatus, to: JobStatus) -> bool:
    """Diz se `current -> to` está na tabela de R1 (spec 07)."""
    return to in ALLOWED_TRANSITIONS[current]


def allowed_sources(to: JobStatus) -> frozenset[JobStatus]:
    """Estados de origem válidos para entrar em `to`; é o `expected` de `set_job_status`."""
    return frozenset(origem for origem, destinos in ALLOWED_TRANSITIONS.items() if to in destinos)
