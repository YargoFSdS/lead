"""Cenários de supressão (spec 08, §7.6). Os steps entram nas tarefas seguintes da T8.

O cenário `@pendente` (R26, etapas do pipeline) é escrito aqui e pulado: a implementação real
das etapas está nas trilhas T1, T4 e T6, e a ponta a ponta roda na Fase 2.
"""

import pytest
from pytest_bdd import scenario, scenarios


@pytest.mark.skip(reason="@pendente: T1, T4 e T6; ponta a ponta na Fase 2")
@scenario(
    "t8/supressao.feature",
    "etapas do pipeline consultam a supressão antes de agir",
)
def test_etapas_do_pipeline_consultam_a_supressao_antes_de_agir() -> None:
    """Pulado: ver o módulo."""


scenarios("t8/supressao.feature")
