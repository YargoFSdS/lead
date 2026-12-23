"""Erros da carga da lista do RadarLead (spec 02 Parte I, R17 e I.10)."""

from __future__ import annotations

from app.core.errors import PermanentError

REGISTRY_SNAPSHOT_INVALID = "REGISTRY_SNAPSHOT_INVALID"
REGISTRY_DIR_NOT_FOUND = "REGISTRY_DIR_NOT_FOUND"
REGISTRY_FILES_MISSING = "REGISTRY_FILES_MISSING"
REGISTRY_READ_ERROR = "REGISTRY_READ_ERROR"
REGISTRY_SNAPSHOT_MISSING = "REGISTRY_SNAPSHOT_MISSING"
REGISTRY_LOAD_STALE = "REGISTRY_LOAD_STALE"


class RegistryLoadError(PermanentError):
    """Falha da carga; `code` é um dos REGISTRY_* acima e é a própria mensagem."""

    def __init__(self, code: str) -> None:
        super().__init__(code, error_code=code)
