"""Importação de CSV: pontos de entrada da T1. Spec 00, §5.9; spec 01, §5."""

from typing import BinaryIO

from app.domain.deps import Deps
from app.domain.models import ImportSummary
from app.services.ingestion.runner import run_companies_import, run_review_import


async def import_companies(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    return await run_companies_import(deps, stream=stream, filename=filename)


async def import_review_decisions(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    return await run_review_import(deps, stream=stream, filename=filename)
