"""Tarifas por provedor e operação (spec 00 §3.6, §5.1.7, R10)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.core.errors import ConfigError, TariffNotFoundError

DEFAULT_TARIFFS_PATH = Path("config/tariffs.toml")

_OPERATIONS = frozenset({"search", "match", "verify"})
_QUANTUM = Decimal("0.000001")
_INVALID = "CONFIG_TARIFFS_INVALID"


def _invalid(message: str) -> ConfigError:
    return ConfigError(message, error_code=_INVALID)


@dataclass(frozen=True)
class _Entry:
    provider: str
    operation: str
    usd_per_unit: Decimal
    valid_from: date
    valid_to: date | None

    def covers(self, on: date) -> bool:
        return self.valid_from <= on and (self.valid_to is None or on <= self.valid_to)


def _require_date(on: object) -> None:
    if isinstance(on, datetime) or not isinstance(on, date):
        raise TypeError("on must be a date, not a datetime")


class Tariffs:
    def __init__(self, entries: list[_Entry]) -> None:
        self._entries = entries

    def unit_cost(self, provider: str, operation: str, on: date) -> Decimal:
        _require_date(on)
        for e in self._entries:
            if e.provider == provider and e.operation == operation and e.covers(on):
                return e.usd_per_unit
        raise TariffNotFoundError(f"no tariff for {provider}/{operation} on {on.isoformat()}")

    def cost(self, provider: str, operation: str, units: int, on: date) -> Decimal:
        _require_date(on)
        if units < 0:
            raise ValueError("units must be >= 0")
        return (self.unit_cost(provider, operation, on) * units).quantize(
            _QUANTUM, rounding="ROUND_HALF_UP"
        )


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str):
        raise _invalid(f"{field} must be a YYYY-MM-DD string")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _invalid(f"{field} must be a YYYY-MM-DD string") from None


def _parse_entry(raw: Any) -> _Entry:
    if not isinstance(raw, dict):
        raise _invalid("tariff entry must be a table")
    provider = raw.get("provider")
    if not isinstance(provider, str) or not provider or provider != provider.lower():
        raise _invalid("provider must be a lowercase string")
    operation = raw.get("operation")
    if operation not in _OPERATIONS:
        raise _invalid("unknown operation")
    price_raw = raw.get("usd_per_unit")
    if not isinstance(price_raw, str):
        raise _invalid("usd_per_unit must be a decimal string")
    try:
        price = Decimal(price_raw)
    except InvalidOperation:
        raise _invalid("usd_per_unit must be a decimal string") from None
    if not price.is_finite() or price < 0:
        raise _invalid("usd_per_unit must be >= 0")
    if provider != "fake" and price == 0:
        raise _invalid("usd_per_unit must be > 0 for a real provider")
    if price == 0:
        price = Decimal(0)
    valid_from = _parse_date(raw.get("valid_from"), "valid_from")
    valid_to = _parse_date(raw["valid_to"], "valid_to") if "valid_to" in raw else None
    if valid_to is not None and valid_to < valid_from:
        raise _invalid("valid_to before valid_from")
    return _Entry(provider, operation, price, valid_from, valid_to)


def _overlap(a: _Entry, b: _Entry) -> bool:
    a_end = a.valid_to or date.max
    b_end = b.valid_to or date.max
    return a.valid_from <= b_end and b.valid_from <= a_end


def load_tariffs(path: Path = DEFAULT_TARIFFS_PATH) -> Tariffs:
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise _invalid(f"cannot read tariffs file: {type(exc).__name__}") from exc
    version = data.get("version")
    if isinstance(version, bool) or version != 1:
        raise _invalid("version must be 1")
    raw_entries = data.get("tariff", [])
    if not isinstance(raw_entries, list):
        raise _invalid("tariff must be an array of tables")
    entries = [_parse_entry(r) for r in raw_entries]
    for i, a in enumerate(entries):
        for b in entries[i + 1 :]:
            if a.provider == b.provider and a.operation == b.operation and _overlap(a, b):
                raise _invalid(f"overlapping validity for {a.provider}/{a.operation}")
    return Tariffs(entries)
