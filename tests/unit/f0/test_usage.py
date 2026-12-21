"""Testes de app/core/usage.py (canal de consumo)."""

import asyncio
from decimal import Decimal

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
