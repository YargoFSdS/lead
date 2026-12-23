"""Fixture `handlers` dos cenários da Fase 0 (pedidos t6-002, D1, e t4-002).

Os cenários "com stubs" da Fase 0 afirmam que toda etapa sem contato termina `DONE`.
Quando uma trilha entrega o handler real de uma etapa, `build_handler` deixa de ser
passagem; aqui essas etapas voltam a ser `PassThroughHandler`, para os cenários
aprovados continuarem exercitando os stubs. Cada trilha acrescenta as suas etapas.
"""

from __future__ import annotations

import pytest

from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler
from app.wiring import build_handlers

# Etapas cujo handler real já foi entregue pela trilha dona.
ETAPAS_COM_HANDLER_REAL: tuple[Step, ...] = (
    Step.REGISTRY,
    Step.DOMAIN_FREE,
    Step.DOMAIN_PAID,
    Step.CONTACTS,
    Step.VALIDATE_FREE,
    Step.VALIDATE_PAID,
)


@pytest.fixture
def handlers(deps: Deps) -> dict[Step, StepHandler]:
    montados = build_handlers(deps)
    for etapa in ETAPAS_COM_HANDLER_REAL:
        # O stub de REGISTRY marca a empresa ELIGIBLE (spec 00, §5.9); para isso precisa de `deps`.
        montados[etapa] = PassThroughHandler(etapa, deps if etapa is Step.REGISTRY else None)
    return montados
