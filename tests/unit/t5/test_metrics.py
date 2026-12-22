"""Taxa de UNKNOWN (spec 05 §6.1 R10; §8 test_metrics.py)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.enums import Department
from app.services.classification.metrics import unknown_rate


@pytest.mark.parametrize(
    ("counts", "esperado"),
    [
        ({Department.UNKNOWN: 25, Department.SALES: 50, Department.GENERAL: 25}, "0.2500"),
        ({Department.UNKNOWN: 0, Department.SALES: 10}, "0.0000"),
        ({Department.UNKNOWN: 7}, "1.0000"),
        ({Department.UNKNOWN: 1, Department.SALES: 2}, "0.3333"),
    ],
)
def test_unknown_rate_divides_unknown_by_total(
    counts: dict[Department, int], esperado: str
) -> None:
    resultado = unknown_rate(counts)

    assert resultado == Decimal(esperado)
    assert str(resultado) == esperado


def test_empty_counts_returns_none() -> None:
    assert unknown_rate({}) is None


def test_all_zero_counts_returns_none_without_division_by_zero() -> None:
    assert unknown_rate({Department.SALES: 0, Department.UNKNOWN: 0}) is None


def test_missing_unknown_key_counts_as_zero() -> None:
    resultado = unknown_rate({Department.SALES: 3})

    assert resultado == Decimal("0.0000")
    assert str(resultado) == "0.0000"


@pytest.mark.parametrize(
    ("unknown", "total_outros", "esperado"),
    [
        (1, 2, "0.3333"),  # 1/3
        (2, 1, "0.6667"),  # 2/3
        (1, 7, "0.1250"),  # 1/8
        (1, 15, "0.0625"),  # 1/16
        (1, 31, "0.0313"),  # 1/32 = 0.03125, ROUND_HALF_UP
    ],
)
def test_rounding_uses_four_decimal_places_half_up(
    unknown: int, total_outros: int, esperado: str
) -> None:
    resultado = unknown_rate({Department.UNKNOWN: unknown, Department.SALES: total_outros})

    assert resultado == Decimal(esperado)
    assert str(resultado) == esperado


def test_result_always_has_four_decimal_places() -> None:
    for counts in (
        {Department.UNKNOWN: 1, Department.SALES: 2},
        {Department.UNKNOWN: 0, Department.SALES: 10},
        {Department.UNKNOWN: 7},
        {Department.SALES: 3},
    ):
        resultado = unknown_rate(counts)
        assert resultado is not None
        assert resultado.as_tuple().exponent == -4


def test_result_is_decimal_never_float() -> None:
    resultado = unknown_rate({Department.UNKNOWN: 1, Department.SALES: 2})

    assert isinstance(resultado, Decimal)
    assert not isinstance(resultado, float)


def test_negative_unknown_count_raises_value_error() -> None:
    with pytest.raises(ValueError, match="negativa"):
        unknown_rate({Department.UNKNOWN: -1})


def test_negative_other_count_raises_value_error() -> None:
    with pytest.raises(ValueError, match="negativa"):
        unknown_rate({Department.SALES: -1, Department.UNKNOWN: 2})
