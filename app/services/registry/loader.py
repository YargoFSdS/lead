"""Carga do registro (stub da Fase 0; T2 substitui o corpo). Spec 00, §5.9."""

from pathlib import Path

from app.domain.deps import Deps
from app.domain.models import RegistryLoadSummary


async def load_registry(deps: Deps, *, directory: Path, snapshot: str) -> RegistryLoadSummary:
    raise NotImplementedError("T2: load_registry")
