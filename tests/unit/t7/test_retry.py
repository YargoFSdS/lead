"""Testes de compute_retry_delay (spec 07, R9). Sem banco, sem rede, sem sleep."""

from __future__ import annotations

import math
import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.worker.retry import compute_retry_delay

BASE = 2.0
CAP = 300.0
RETRY_AFTER_CAP = 3600.0


class FixedRng(random.Random):
    """Dublê de rng: uniform devolve sempre o valor fixo informado."""

    def __init__(self, value: float) -> None:
        super().__init__(0)
        self._value = value

    def uniform(self, a: float, b: float) -> float:
        return self._value


def _delay(
    attempt: int,
    *,
    uniform: float = 0.0,
    retry_after: float | None = None,
    cap: float = CAP,
    retry_after_cap: float = RETRY_AFTER_CAP,
) -> float:
    return compute_retry_delay(
        attempt,
        base=BASE,
        cap=cap,
        retry_after=retry_after,
        retry_after_cap=retry_after_cap,
        rng=FixedRng(uniform),
    )


@pytest.mark.parametrize(("attempt", "esperado"), [(1, 2.0), (2, 4.0), (3, 8.0)])
def test_jitter_zero_cresce_exponencial_a_partir_da_base(attempt: int, esperado: float) -> None:
    assert _delay(attempt, uniform=0.0) == esperado


@pytest.mark.parametrize(
    ("attempt", "limite"),
    [(1, 4.0), (2, 6.0), (3, 10.0)],
)
def test_jitter_maximo_fica_abaixo_do_proximo_intervalo(attempt: int, limite: float) -> None:
    delay = _delay(attempt, uniform=1.999)
    assert delay < limite
    assert delay >= _delay(attempt, uniform=0.0)


def test_tentativa_alta_respeita_o_teto_sem_estouro() -> None:
    assert _delay(20, uniform=0.0) == CAP
    assert _delay(20, uniform=1.999) == CAP


def test_tentativa_muito_alta_nao_estoura_o_calculo() -> None:
    assert _delay(5000, uniform=1.999) == CAP


def test_retry_after_maior_que_o_intervalo_calculado_e_respeitado() -> None:
    assert _delay(1, uniform=0.0, retry_after=60.0) >= 60.0


def test_retry_after_menor_que_o_exponencial_mantem_o_exponencial() -> None:
    assert _delay(1, uniform=0.0, retry_after=1.0) == 2.0


def test_retry_after_abusivo_e_limitado_pelo_teto_de_retry_after() -> None:
    assert _delay(1, uniform=0.0, retry_after=86400.0, retry_after_cap=3600.0) == 3600.0


@pytest.mark.parametrize("retry_after", [-1.0, math.nan, math.inf])
def test_retry_after_invalido_e_ignorado(retry_after: float) -> None:
    assert _delay(1, uniform=0.0, retry_after=retry_after) == _delay(1, uniform=0.0)


def test_sem_retry_after_usa_apenas_o_exponencial() -> None:
    assert _delay(2, uniform=0.0, retry_after=None) == 4.0


@given(
    attempt=st.integers(min_value=1, max_value=200),
    base=st.floats(min_value=0.001, max_value=60.0, allow_nan=False, allow_infinity=False),
    cap=st.floats(min_value=0.001, max_value=10_000.0, allow_nan=False, allow_infinity=False),
    retry_after_cap=st.floats(
        min_value=0.0, max_value=10_000.0, allow_nan=False, allow_infinity=False
    ),
    retry_after=st.one_of(
        st.none(),
        st.floats(allow_nan=True, allow_infinity=True),
    ),
    fracao=st.floats(min_value=0.0, max_value=1.0),
)
def test_atraso_sempre_positivo_e_limitado_pelo_maior_teto(
    attempt: int,
    base: float,
    cap: float,
    retry_after_cap: float,
    retry_after: float | None,
    fracao: float,
) -> None:
    rng = FixedRng(base * fracao)
    delay = compute_retry_delay(
        attempt,
        base=base,
        cap=cap,
        retry_after=retry_after,
        retry_after_cap=retry_after_cap,
        rng=rng,
    )
    assert 0 < delay <= max(cap, retry_after_cap)
