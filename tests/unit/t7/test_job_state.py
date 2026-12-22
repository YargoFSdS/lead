"""Máquina de estados do job (T7-13, spec 07 R1; testes puros, sem banco)."""

from __future__ import annotations

from itertools import product

from app.domain.constants import TERMINAL_JOB_STATUSES
from app.domain.enums import JobStatus
from app.worker.job_state import ALLOWED_TRANSITIONS, allowed_sources, can_transition

Q = JobStatus.QUEUED
R = JobStatus.RUNNING
P = JobStatus.PAUSED_BUDGET
C = JobStatus.COMPLETED
CE = JobStatus.COMPLETED_WITH_ERRORS
F = JobStatus.FAILED
X = JobStatus.CANCELLED

# Tabela de R1 da spec 07: exatamente estes 9 pares são permitidos.
PERMITIDAS: frozenset[tuple[JobStatus, JobStatus]] = frozenset(
    {
        (Q, R),
        (Q, X),
        (R, P),
        (R, C),
        (R, CE),
        (R, F),
        (R, X),
        (P, X),
        (P, F),
    }
)


def test_tabela_tem_nove_transicoes() -> None:
    assert len(PERMITIDAS) == 9


def test_todos_os_49_pares_batem_com_a_tabela_r1() -> None:
    assert len(list(product(JobStatus, JobStatus))) == 49
    for origem, destino in product(JobStatus, JobStatus):
        esperado = (origem, destino) in PERMITIDAS
        assert can_transition(origem, destino) is esperado, (origem, destino)


def test_queued_para_failed_e_recusado() -> None:
    assert can_transition(Q, F) is False


def test_allowed_transitions_tem_so_os_pares_da_tabela() -> None:
    pares = {(o, d) for o, destinos in ALLOWED_TRANSITIONS.items() for d in destinos}
    assert pares == PERMITIDAS


def test_allowed_sources_de_cancelled_sao_queued_running_e_paused() -> None:
    assert allowed_sources(X) == frozenset({Q, R, P})


def test_allowed_sources_de_failed_sao_running_e_paused() -> None:
    assert allowed_sources(F) == frozenset({R, P})


def test_allowed_sources_de_queued_e_vazio() -> None:
    assert allowed_sources(Q) == frozenset()


def test_allowed_sources_bate_com_can_transition() -> None:
    for origem, destino in product(JobStatus, JobStatus):
        assert (origem in allowed_sources(destino)) is can_transition(origem, destino)


def test_estados_terminais_nao_tem_saida() -> None:
    for estado in TERMINAL_JOB_STATUSES:
        assert ALLOWED_TRANSITIONS.get(estado, frozenset()) == frozenset(), estado
        for destino in JobStatus:
            assert can_transition(estado, destino) is False, (estado, destino)


def test_paused_budget_nao_e_terminal() -> None:
    assert P not in TERMINAL_JOB_STATUSES
