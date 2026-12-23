"""Carga do cadastro depois da importação de empresas (spec 08, R4 item 8).

A rota copia o upload para `lista.csv` num diretório temporário e chama a carga da T2. Nada aqui
cria job: quem cria é o cliente. O arquivo bruto não sobra em disco.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.domain.deps import Deps
from app.services.registry.errors import REGISTRY_FILES_MISSING, RegistryLoadError
from app.services.registry.loader import load_registry

LISTA_NOME = "lista.csv"


@dataclass(frozen=True)
class PostImportResult:
    registry_loaded: bool


def _copia(stream: BinaryIO, destino: Path) -> None:
    with destino.open("wb") as saida:
        shutil.copyfileobj(stream, saida)


async def after_companies_import(
    deps: Deps, *, import_id: UUID, stream: BinaryIO
) -> PostImportResult:
    """Carrega o cadastro com o fluxo do upload; devolve se a lista do RadarLead foi reconhecida.

    `import_id` fica na assinatura para a rota (que registra o evento) e para os testes; a carga
    não depende dele. Lista não reconhecida (`REGISTRY_FILES_MISSING`) é `False`, não erro.
    """
    del import_id  # só a rota usa; a carga não depende dele
    snapshot = deps.clock.now().astimezone(UTC).strftime("%Y-%m")
    with tempfile.TemporaryDirectory() as diretorio:
        caminho = Path(diretorio)
        await asyncio.to_thread(_copia, stream, caminho / LISTA_NOME)
        try:
            resumo = await load_registry(deps, directory=caminho, snapshot=snapshot)
        except RegistryLoadError as exc:
            if exc.code == REGISTRY_FILES_MISSING:
                return PostImportResult(registry_loaded=False)
            raise
    return PostImportResult(registry_loaded=resumo.files_read >= 1)
