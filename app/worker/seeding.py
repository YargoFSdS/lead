"""Semeadura paginada (spec 07, R3)."""

from __future__ import annotations

from app.domain.deps import Deps
from app.repositories.models import JobRow


async def seed_next_page(deps: Deps, job: JobRow) -> bool:
    raise NotImplementedError("T7: seed_next_page")
