"""Importação de CSV (stub da Fase 0; T1 substitui o corpo). Spec 00, §5.9."""

from typing import BinaryIO

from app.domain.deps import Deps
from app.domain.models import ImportSummary


async def import_companies(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    raise NotImplementedError("T1: import_companies")


async def import_review_decisions(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    raise NotImplementedError("T1: import_review_decisions")
