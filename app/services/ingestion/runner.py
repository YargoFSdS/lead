"""Runner da importação (interno da T1; spec 01 §5). T1-01: só as assinaturas, com corpo de stub."""

from __future__ import annotations

from collections.abc import Callable
from typing import BinaryIO

from app.core.normalize import is_free_email_domain
from app.domain.deps import Deps
from app.domain.models import ImportSummary


async def run_companies_import(
    deps: Deps,
    *,
    stream: BinaryIO,
    filename: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> ImportSummary:
    raise NotImplementedError("T1: run_companies_import")


async def run_review_import(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary:
    raise NotImplementedError("T1: run_review_import")
