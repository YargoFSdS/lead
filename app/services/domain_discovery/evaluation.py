"""Avaliação de domínios contra o golden (stub da Fase 0; T3 substitui). Spec 00, §5.9."""

from pathlib import Path

from app.domain.deps import Deps
from app.domain.models import EvalReport


async def evaluate_domains(deps: Deps, *, golden: Path) -> EvalReport:
    raise NotImplementedError("T3: evaluate_domains")
