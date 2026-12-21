"""Aplicação das decisões de revisão (stub da Fase 0; T8 substitui). Spec 00, §5.9."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import ReviewDecisionReport, ReviewDecisionRow


async def apply_review_decisions(
    session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
) -> ReviewDecisionReport:
    raise NotImplementedError("T8: apply_review_decisions")
