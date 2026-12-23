"""Troca do stub de REGISTRY pelo handler real (spec 02 Parte I, I.13; R12). Sem rede nem banco."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from app.core.settings import Settings
from app.domain.enums import Step
from app.services.registry import handler as registry_handler
from app.services.registry.handler import RegistryStepHandler
from app.wiring import build_deps, build_handlers


def test_build_handler_devolve_handler_real_da_etapa_registry() -> None:
    # R12: build_handler não depende de deps para montar a classe; object() basta.
    handler = registry_handler.build_handler(cast(Any, object()))
    assert isinstance(handler, RegistryStepHandler)
    assert handler.step is Step.REGISTRY


def test_handler_py_nao_importa_o_stub() -> None:
    texto = Path(registry_handler.__file__).read_text(encoding="utf-8")
    assert "_stub" not in texto
    assert "PassThroughHandler" not in texto


def test_build_handlers_aceita_o_handler_real_da_etapa_registry() -> None:
    deps = build_deps(Settings(_env_file=None))  # type: ignore[call-arg]
    handlers = build_handlers(deps)
    assert Step.REGISTRY in handlers
    assert isinstance(handlers[Step.REGISTRY], RegistryStepHandler)
