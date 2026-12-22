"""Atraso do retry (spec 07, R9). Função pura."""

from __future__ import annotations

import math
import random

# Dobrar um float positivo mais de 1100 vezes ultrapassa qualquer teto finito,
# então o laço para antes de estourar e o resultado segue exato.
_MAX_DOUBLINGS = 1100


def _exponential(attempt: int, *, base: float, cap: float) -> float:
    """min(cap, base * 2 ** (attempt - 1)), sem estouro de ponto flutuante."""
    value = min(cap, base)
    for _ in range(min(attempt - 1, _MAX_DOUBLINGS)):
        if value >= cap:
            break
        value = min(cap, value * 2.0)
    return value


def compute_retry_delay(
    attempt: int,
    *,
    base: float,
    cap: float,
    retry_after: float | None,
    retry_after_cap: float,
    rng: random.Random,
) -> float:
    """Atraso em segundos até a próxima tentativa (R9).

    `attempt` é a tentativa que acabou de falhar (1 na primeira falha).
    `Retry-After` negativo, NaN ou infinito é ignorado; quando válido, o
    atraso é no mínimo `min(retry_after, retry_after_cap)`.
    """
    exp = _exponential(attempt, base=base, cap=cap)
    delay = min(cap, exp + rng.uniform(0.0, base))
    if retry_after is not None and math.isfinite(retry_after) and retry_after >= 0:
        delay = max(delay, min(retry_after, retry_after_cap))
    return delay
