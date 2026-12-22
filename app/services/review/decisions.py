"""Aplicação das decisões de revisão (spec 00, §5.9; T8-40). Delega a `applier.apply_decisions`."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import ReviewDecisionReport, ReviewDecisionRow
from app.services.review.applier import apply_decisions


async def apply_review_decisions(
    session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
) -> ReviewDecisionReport:
    return await apply_decisions(session, rows, now=now)
