"""CNPJ (R1, R2): validação, normalização e gerador de teste."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.normalize import (
    CnpjError,
    cnpj_check_digits,
    cnpj_is_head,
    cnpj_root,
    format_cnpj,
    is_valid_cnpj,
    normalize_cnpj,
)
from tests.fixtures.cnpj import CnpjFactory

BASE_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


@pytest.mark.parametrize(
    ("base", "dv"),
    [
        ("112223330001", "81"),
        ("112223330002", "62"),
        ("12ABC34501DE", "35"),
        ("AB12CD340001", "84"),
        ("ZZ99XX880001", "10"),
    ],
)
def test_check_digits_vectors(base: str, dv: str) -> None:
    assert cnpj_check_digits(base) == dv


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" 11.222.333/0001-81 ", "11222333000181"),
        ("12.abc.345/01de-35", "12ABC34501DE35"),
        ("11222333000181", "11222333000181"),
    ],
)
def test_normalize_ok(raw: str, expected: str) -> None:
    assert normalize_cnpj(raw) == expected
    assert is_valid_cnpj(raw)


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("1122233300018", "CNPJ_FORMAT"),
        ("112223330001811", "CNPJ_FORMAT"),
        ("12ABC34501DE3A", "CNPJ_FORMAT"),
        ("12ÁBC34501DE35", "CNPJ_FORMAT"),
        ("12ABC34501DE3\u0661", "CNPJ_FORMAT"),
        ("", "CNPJ_FORMAT"),
        ("AAAAAAAAAAAAAA", "CNPJ_FORMAT"),
        ("00000000000000", "CNPJ_REPEATED"),
        ("11222333000180", "CNPJ_CHECK_DIGIT"),
    ],
)
def test_normalize_refused(raw: str, reason: str) -> None:
    with pytest.raises(CnpjError) as exc:
        normalize_cnpj(raw)
    assert exc.value.reason == reason
    assert str(exc.value) == reason
    assert not is_valid_cnpj(raw)


def test_error_message_has_no_input() -> None:
    with pytest.raises(CnpjError) as exc:
        normalize_cnpj("12ABC34501DE3A")
    assert "12ABC" not in str(exc.value)
    assert "12ABC" not in repr(exc.value)


def test_root_head_format() -> None:
    assert cnpj_root("11222333000181") == "11222333"
    assert cnpj_is_head("11222333000181") is True
    assert cnpj_is_head("11222333000262") is False
    assert format_cnpj("11222333000181") == "11.222.333/0001-81"


@pytest.mark.parametrize("fn", [cnpj_root, cnpj_is_head, format_cnpj])
def test_helpers_need_14_chars(fn: Callable[[str], object]) -> None:
    with pytest.raises(ValueError, match="14"):
        fn("1122233300018")


@given(st.text(alphabet=BASE_ALPHABET, min_size=12, max_size=12).filter(lambda s: len(set(s)) > 1))
def test_property_roundtrip(base: str) -> None:
    value = base + cnpj_check_digits(base)
    if len(set(value)) == 1:  # pragma: no cover
        return
    assert normalize_cnpj(value) == value
    for pos in (12, 13):
        for d in "0123456789":
            if d != value[pos]:
                bad = value[:pos] + d + value[pos + 1 :]
                with pytest.raises(CnpjError) as exc:
                    normalize_cnpj(bad)
                assert exc.value.reason in {"CNPJ_CHECK_DIGIT", "CNPJ_REPEATED"}
                if len(set(bad)) > 1:
                    assert exc.value.reason == "CNPJ_CHECK_DIGIT"


def test_factory_agrees_with_normalize() -> None:
    factory = CnpjFactory()
    for _ in range(100):
        n = factory.numeric()
        assert normalize_cnpj(n) == n
        assert n.isdigit()
    for _ in range(100):
        a = factory.alphanumeric()
        assert normalize_cnpj(a) == a
        assert any(c.isalpha() for c in a[:8])


def test_factory_guarantees() -> None:
    f1, f2 = CnpjFactory(), CnpjFactory()
    gen1 = [f1.numeric() for _ in range(20)] + [f1.alphanumeric() for _ in range(20)]
    gen2 = [f2.numeric() for _ in range(20)] + [f2.alphanumeric() for _ in range(20)]
    assert gen1 == gen2
    roots = [c[:8] for c in gen1]
    assert len(set(roots)) == len(roots)
    from tests.fixtures.cnpj import RESERVED_ROOTS

    assert not set(roots) & RESERVED_ROOTS
    head = f1.numeric()
    branch = f1.branch_of(head)
    assert branch[:8] == head[:8]
    assert branch[8:12] == "0002"
    assert normalize_cnpj(branch) == branch
    bad = f1.invalid_check_digit()
    with pytest.raises(CnpjError) as exc:
        normalize_cnpj(bad)
    assert exc.value.reason == "CNPJ_CHECK_DIGIT"
    assert f1.numeric(root="99887766", order="0003")[8:12] == "0003"
