"""Tarifas (R10): vigência, arredondamento e validação do formato."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.errors import ConfigError, TariffNotFoundError
from app.core.tariffs import load_tariffs

FIXTURE = Path("tests/fixtures/f0/tariffs_teste.toml")

ENTRY = """
[[tariff]]
provider = "brave"
operation = "{op}"
unit = "request"
usd_per_unit = {price}
valid_from = "{vf}"
{extra}
"""


def _write(tmp_path: Path, body: str, version: int = 1) -> Path:
    p = tmp_path / "t.toml"
    p.write_text(f"version = {version}\n{body}", encoding="utf-8")
    return p


def _entry(
    op: str = "search", price: str = '"0.005"', vf: str = "2026-01-01", extra: str = ""
) -> str:
    return ENTRY.format(op=op, price=price, vf=vf, extra=extra)


def test_cost_current() -> None:
    t = load_tariffs(FIXTURE)
    assert t.cost("brave", "search", 1000, date(2026, 12, 21)) == Decimal("5.000000")


def test_validity_inclusive_both_ends() -> None:
    t = load_tariffs(FIXTURE)
    assert t.cost("brave", "search", 1000, date(2026, 6, 30)) == Decimal("3.000000")
    assert t.cost("brave", "search", 1000, date(2026, 7, 1)) == Decimal("5.000000")


def test_before_first_validity() -> None:
    with pytest.raises(TariffNotFoundError):
        load_tariffs(FIXTURE).unit_cost("brave", "search", date(2025, 12, 31))


def test_unknown_provider() -> None:
    with pytest.raises(TariffNotFoundError):
        load_tariffs(FIXTURE).cost("desconhecido", "search", 1, date(2026, 12, 21))


def test_rounding_half_up(tmp_path: Path) -> None:
    p = _write(tmp_path, _entry(price='"0.0000005"'))
    assert load_tariffs(p).cost("brave", "search", 1, date(2026, 2, 1)) == Decimal("0.000001")


def test_negative_units() -> None:
    with pytest.raises(ValueError, match="units"):
        load_tariffs(FIXTURE).cost("brave", "search", -1, date(2026, 12, 21))


@pytest.mark.parametrize(
    ("body", "version"),
    [
        (_entry(price="0.005"), 1),
        (_entry(), 2),
        (_entry(price='"-1"'), 1),
        (_entry(price='"abc"'), 1),
        (_entry() + _entry(vf="2026-06-01"), 1),
        (_entry(extra='valid_to = "2025-12-31"'), 1),
        (_entry(op="web_search"), 1),
        (_entry(vf="01/01/2026"), 1),
    ],
)
def test_invalid_files(tmp_path: Path, body: str, version: int) -> None:
    with pytest.raises(ConfigError) as exc:
        load_tariffs(_write(tmp_path, body, version))
    assert exc.value.code == "CONFIG_TARIFFS_INVALID"


def test_invalid_toml_syntax(tmp_path: Path) -> None:
    p = tmp_path / "t.toml"
    p.write_text("version = [", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_tariffs(p)
    assert exc.value.code == "CONFIG_TARIFFS_INVALID"


@pytest.mark.parametrize("op", ["search", "match", "verify"])
def test_repo_tariffs_have_fake(op: str) -> None:
    assert load_tariffs().unit_cost("fake", op, date(2026, 12, 21)) == Decimal("0")


def test_data_hora_recusada() -> None:
    t = load_tariffs(FIXTURE)
    agora = datetime(2026, 12, 21, tzinfo=UTC)
    with pytest.raises(TypeError):
        t.cost("brave", "search", 1, agora)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        t.unit_cost("brave", "search", agora)  # type: ignore[arg-type]


@pytest.mark.parametrize("price", ['"0"', '"-0"', '"0.000"'])
def test_provedor_real_com_preco_zero(tmp_path: Path, price: str) -> None:
    with pytest.raises(ConfigError) as exc:
        load_tariffs(_write(tmp_path, _entry(price=price)))
    assert exc.value.code == "CONFIG_TARIFFS_INVALID"


def test_fake_zero_normaliza_menos_zero(tmp_path: Path) -> None:
    body = _entry().replace('provider = "brave"', 'provider = "fake"').replace('"0.005"', '"-0"')
    t = load_tariffs(_write(tmp_path, body))
    custo = t.unit_cost("fake", "search", date(2026, 2, 1))
    assert custo == 0
    assert not custo.is_signed()
