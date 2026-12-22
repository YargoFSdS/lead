"""Varredura do score sobre o produto inteiro de entradas (spec 05, §7.2 e §9).

Roda `sweep()` uma vez por sessão (cache no próprio helper): 3 870 720 combinações.
Sem banco, rede ou relógio.
"""

from __future__ import annotations

from tests.fixtures.t5.score_inputs import EXPECTED_COUNT, sweep


def test_varredura_cobre_o_produto_inteiro_sem_violacao() -> None:
    relatorio = sweep()
    assert relatorio.count == EXPECTED_COUNT
    assert relatorio.violations == ()
