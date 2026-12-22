"""Aplicação das decisões de revisão (spec 08, §5.3; R21 e R22).

Nesta etapa é só o stub; a lógica entra nas tarefas seguintes da T8.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import ReviewDecisionReport, ReviewDecisionRow


async def apply_decisions(
    session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
) -> ReviewDecisionReport:
    raise NotImplementedError("T8: apply_decisions")
