from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.clock import FrozenClock, SystemClock

START = datetime(2026, 1, 1, tzinfo=UTC)


def test_system_clock_utc() -> None:
    assert SystemClock().now().tzinfo == UTC


def test_system_monotonic_nao_decresce() -> None:
    c = SystemClock()
    a = c.monotonic()
    assert c.monotonic() >= a


async def test_system_sleep() -> None:
    await SystemClock().sleep(0)


def test_frozen_exige_fuso() -> None:
    with pytest.raises(ValueError, match="tzinfo"):
        FrozenClock(datetime(2026, 1, 1))  # noqa: DTZ001


def test_advance_equivalentes() -> None:
    a, b = FrozenClock(START), FrozenClock(START)
    a.advance(60)
    b.advance(timedelta(minutes=1))
    assert a.now() == b.now() == START + timedelta(minutes=1)
    assert a.monotonic() == b.monotonic() == 60.0


def test_set_exige_fuso() -> None:
    c = FrozenClock(START)
    with pytest.raises(ValueError, match="tzinfo"):
        c.set(datetime(2026, 1, 2))  # noqa: DTZ001


def test_advance_negativo() -> None:
    c = FrozenClock(START)
    with pytest.raises(ValueError, match="negativo"):
        c.advance(-1)
    with pytest.raises(ValueError, match="negativo"):
        c.advance(timedelta(seconds=-1))


async def test_sleep_registra_e_avanca() -> None:
    c = FrozenClock(START)
    await c.sleep(5)
    assert c.slept == [5]
    assert c.now() == START + timedelta(seconds=5)
    assert c.monotonic() == 5.0


def test_monotonic_comeca_zero_e_ignora_set() -> None:
    c = FrozenClock(START)
    assert c.monotonic() == 0.0
    c.advance(10)
    c.set(START + timedelta(days=3))
    assert c.now() == START + timedelta(days=3)
    assert c.monotonic() == 10.0


def test_frozen_normaliza_para_utc() -> None:
    brt = timezone(timedelta(hours=-3))
    c = FrozenClock(datetime(2026, 1, 1, 9, 0, tzinfo=brt))
    assert c.now().utcoffset() == timedelta(0)
    assert c.now().tzinfo is UTC
    assert c.now() == datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    c.set(datetime(2026, 1, 2, 9, 0, tzinfo=brt))
    assert c.now().tzinfo is UTC
    assert c.now() == datetime(2026, 1, 2, 12, 0, tzinfo=UTC)


async def test_sleep_negativo_nao_registra() -> None:
    c = FrozenClock(START)
    with pytest.raises(ValueError, match="negativo"):
        await c.sleep(-1)
    assert c.slept == []
