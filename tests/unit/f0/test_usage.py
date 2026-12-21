"""Testes de app/core/usage.py (canal de consumo)."""

import asyncio
from decimal import Decimal

import pytest

from app.core.usage import Charge, current_charge, report_usage


def _charge() -> Charge:
    return Charge(provider="p", operation="search", units=1, estimated_cost_usd=Decimal("0.01"))


def test_report_usage_without_charge_is_noop() -> None:
    assert current_charge.get() is None
    report_usage(units=1)


def test_report_usage_fills_current_charge() -> None:
    charge = _charge()
    token = current_charge.set(charge)
    try:
        report_usage(units=3, actual_cost_usd=Decimal("0.02"), metadata={"model": "m"})
    finally:
        current_charge.reset(token)
    assert charge.actual_units == 3
    assert charge.actual_cost_usd == Decimal("0.02")
    assert charge.metadata == {"model": "m"}
    assert charge.reported is True


def test_concurrent_tasks_see_only_own_charge() -> None:
    async def worker(units: int) -> Charge:
        charge = _charge()
        current_charge.set(charge)
        await asyncio.sleep(0)
        report_usage(units=units)
        await asyncio.sleep(0)
        return charge

    async def main() -> list[Charge]:
        return list(await asyncio.gather(worker(1), worker(2)))

    first, second = asyncio.run(main())
    assert first.actual_units == 1
    assert second.actual_units == 2
    assert current_charge.get() is None


def test_report_zero_units_and_zero_cost() -> None:
    charge = _charge()
    token = current_charge.set(charge)
    try:
        report_usage(units=0, actual_cost_usd=Decimal("0"))
    finally:
        current_charge.reset(token)
    assert charge.actual_units == 0
    assert charge.actual_cost_usd == Decimal("0")
    assert charge.reported is True


def test_report_without_arguments_marks_reported() -> None:
    charge = _charge()
    token = current_charge.set(charge)
    try:
        report_usage()
    finally:
        current_charge.reset(token)
    assert charge.reported is True
    assert charge.actual_units is None
    assert charge.actual_cost_usd is None


def test_metadata_accumulates_across_calls() -> None:
    charge = _charge()
    token = current_charge.set(charge)
    try:
        report_usage(metadata={"model": "m"})
        report_usage(metadata={"input_tokens": 10})
    finally:
        current_charge.reset(token)
    assert charge.metadata == {"model": "m", "input_tokens": 10}


def test_negative_units_rejected() -> None:
    with pytest.raises(ValueError, match="units") as exc:
        _charge().report(units=-7)
    assert "-7" not in str(exc.value)


@pytest.mark.parametrize("bad", [Decimal("-0.5"), Decimal("NaN"), Decimal("Infinity")])
def test_invalid_cost_rejected(bad: Decimal) -> None:
    charge = _charge()
    with pytest.raises(ValueError, match="actual_cost_usd") as exc:
        charge.report(actual_cost_usd=bad)
    assert str(bad) not in str(exc.value)
    assert charge.actual_cost_usd is None


def test_long_metadata_string_rejected() -> None:
    charge = _charge()
    secret = "x" * 257
    with pytest.raises(ValueError, match="metadata") as exc:
        charge.report(metadata={"model": secret})
    assert secret not in str(exc.value)
    assert charge.metadata == {}
    charge.report(metadata={"model": "x" * 256})
