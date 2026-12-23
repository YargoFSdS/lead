"""Códigos de erro da carga do RadarLead (spec 02 Parte I, R17 e I.10)."""

from __future__ import annotations

import pytest

from app.core.errors import PermanentError
from app.services.registry import errors
from app.services.registry.errors import RegistryLoadError

pytestmark = pytest.mark.R17

CODIGOS = (
    "REGISTRY_SNAPSHOT_INVALID",
    "REGISTRY_DIR_NOT_FOUND",
    "REGISTRY_FILES_MISSING",
    "REGISTRY_READ_ERROR",
    "REGISTRY_SNAPSHOT_MISSING",
    "REGISTRY_LOAD_STALE",
)


def test_registry_load_error_carries_its_code_as_message() -> None:
    erro = RegistryLoadError("REGISTRY_FILES_MISSING")

    assert erro.code == "REGISTRY_FILES_MISSING"
    assert str(erro) == "REGISTRY_FILES_MISSING"


def test_registry_load_error_is_permanent_and_not_retryable() -> None:
    erro = RegistryLoadError("REGISTRY_DIR_NOT_FOUND")

    assert isinstance(erro, PermanentError)
    assert erro.retryable is False


@pytest.mark.parametrize("nome", CODIGOS)
def test_error_constant_equals_its_own_name(nome: str) -> None:
    assert getattr(errors, nome) == nome
