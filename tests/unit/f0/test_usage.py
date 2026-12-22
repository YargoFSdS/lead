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


def test_report_sums_units_and_cost_and_merges_metadata() -> None:
    charge = _charge()
    charge.report(units=0, actual_cost_usd=Decimal("0.01"), metadata={"http_status": 503})
    charge.report(units=1, actual_cost_usd=Decimal("0.02"), metadata={"http_status": 200})
    assert charge.actual_units == 1
    assert charge.actual_cost_usd == Decimal("0.03")
    assert charge.metadata == {"http_status": 200}
    charge.report(units=2)
    assert charge.actual_units == 3


def test_report_none_keeps_sums_unset() -> None:
    charge = _charge()
    charge.report(metadata={"model": "m"})
    assert charge.actual_units is None
    assert charge.actual_cost_usd is None


def test_report_after_settled_raises_without_data() -> None:
    charge = _charge()
    charge.settled = True
    with pytest.raises(RuntimeError) as exc:
        charge.report(units=7, actual_cost_usd=Decimal("9.99"), metadata={"model": "segredo"})
    assert "7" not in str(exc.value)
    assert "9.99" not in str(exc.value)
    assert "segredo" not in str(exc.value)
    assert charge.actual_units is None
    assert charge.reported is False


def test_settled_defaults_false() -> None:
    assert _charge().settled is False


def test_rejected_call_leaves_no_partial_effect() -> None:
    charge = _charge()
    with pytest.raises(ValueError, match="metadata"):
        charge.report(units=5, metadata={"model": "ok", "query": "x"})
    assert charge.actual_units is None
    assert charge.metadata == {}
    assert charge.reported is False


@pytest.mark.parametrize(
    "good",
    [
        {"model": "m", "prompt_version": "v1", "reason": "r", "outcome": "ok"},
        {"model": "claude-haiku-4-5", "prompt_version": "v1.2", "reason": "no_key:403"},
        {"input_tokens": 10, "output_tokens": 0, "http_status": 200},
        {"credits": Decimal("1.5")},
        {"model": "x" * 64},
        {"input_tokens": 10**9 - 1, "credits": -(10**9 - 1)},
        {"stage": "free_passed", "reason": "no_mx"},
        {"stage": "domain_cache"},
        {"stage": "provider", "reason": "rate_limited"},
        {"lib": "8.13.0"},
    ],
)
def test_metadata_accepts_allowed(good: dict[str, str | int | Decimal]) -> None:
    charge = _charge()
    charge.report(metadata=good)
    assert charge.metadata == good


@pytest.mark.parametrize(
    "bad",
    [
        {"query": "x"},
        {"email": "a@b.example"},
        {"model": "x" * 65},
        {"model": True},
        {"input_tokens": 1.5},
        {"model": b"x"},
        {"reason": "joao.silva@exemplo.com.br"},
        {"reason": "joao silva"},
        {"outcome": "11987654321"},
        {"model": "a@b"},
        {"model": None},
        {"credits": Decimal("NaN")},
        {"credits": Decimal("Infinity")},
        {"credits": 5511987654321},  # telefone cabe em `int`; teto de 10**9 (revisão final 4, N9)
        {"http_status": -5511987654321},
        {"input_tokens": 10**9},
        {"stage": "a@b.example"},
        {"stage": "x" * 65},
        {"lib": "joao silva"},
        {"stage": 5511987654321},
    ],
)
def test_metadata_rejects_others(bad: dict[str, object]) -> None:
    charge = _charge()
    with pytest.raises(ValueError, match="metadata") as exc:
        charge.report(metadata=bad)  # type: ignore[arg-type]
    for value in bad.values():
        if isinstance(value, str) and len(value) > 3:
            assert value not in str(exc.value)
    assert charge.metadata == {}


def test_decimal_gigante_na_metadata_rejeitado() -> None:
    charge = _charge()
    with pytest.raises(ValueError, match="acima do teto"):
        charge.report(units=0, metadata={"credits": Decimal("5511987654321")})
