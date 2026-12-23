"""Avaliação de domínios contra o golden (stub da Fase 0; T3 substitui). Spec 00, §5.9."""

from dataclasses import dataclass
from pathlib import Path

from app.domain.deps import Deps
from app.domain.models import EvalReport


async def evaluate_domains(deps: Deps, *, golden: Path) -> EvalReport:
    raise NotImplementedError("T3: evaluate_domains")


@dataclass(frozen=True, slots=True)
class GoldenRow:
    line: int
    cnpj: str
    expected_domain: str | None


def load_golden(path: Path) -> list[GoldenRow]:
    raise NotImplementedError("T3: load_golden")


def compute_report(*args: object, **kwargs: object) -> EvalReport:
    """Assinatura definitiva na T3-46 (recebe dados já lidos, sem sessão)."""
    raise NotImplementedError("T3: compute_report")
