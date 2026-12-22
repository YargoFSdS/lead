"""Atraso do retry (spec 07, R9). Função pura; a T7 escreve o corpo."""

from __future__ import annotations

import random


def compute_retry_delay(
    attempt: int,
    *,
    base: float,
    cap: float,
    retry_after: float | None,
    retry_after_cap: float,
    rng: random.Random,
) -> float:
    raise NotImplementedError("T7: compute_retry_delay")
