"""Montagem das dependências dos cenários da T7."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.core.tariffs import Tariffs
from app.domain.deps import Deps
from app.worker.budget import PostgresBudgetGate


def monta_deps(base: Deps, *, fabrica: Any, tariffs: Tariffs, **settings: Any) -> Deps:
    """Troca fábrica de sessão, tarifas e gate; `settings` sobrescreve campos de `Settings`."""
    return replace(
        base,
        session_factory=fabrica,
        tariffs=tariffs,
        settings=base.settings.model_copy(update=settings),
        budget=PostgresBudgetGate(session_factory=fabrica, tariffs=tariffs, clock=base.clock),
    )
