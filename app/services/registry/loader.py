"""Carga do registro a partir da lista do RadarLead (spec 02 Parte I, R17 a R22; I.5).

`load_registry` é a assinatura congelada da spec 00. `run_load` recebe o provedor gratuito por
parâmetro, para os testes injetarem um fictício (I.5).
"""

from collections.abc import Callable
from pathlib import Path

from app.core.normalize import is_free_email_domain
from app.domain.deps import Deps
from app.domain.models import RegistryLoadSummary


async def load_registry(deps: Deps, *, directory: Path, snapshot: str) -> RegistryLoadSummary:
    return await run_load(deps, directory=directory, snapshot=snapshot)


async def run_load(
    deps: Deps,
    *,
    directory: Path,
    snapshot: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> RegistryLoadSummary:
    raise NotImplementedError("T2: load_registry")
