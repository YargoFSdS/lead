"""Testes de app/core/hashing.py (R7)."""

import hashlib
import hmac
import re

import pytest

from app.core.hashing import sha256_hex, value_hash


def test_value_hash_is_hmac_sha256_hex() -> None:
    expected = hmac.new(b"pepper-a", b"contato@empresa.example", hashlib.sha256).hexdigest()
    result = value_hash("contato@empresa.example", b"pepper-a")
    assert result == expected
    assert re.fullmatch(r"[0-9a-f]{64}", result)


def test_value_hash_depends_on_pepper() -> None:
    assert value_hash("x", b"a") != value_hash("x", b"b")


def test_value_hash_empty_pepper_raises() -> None:
    with pytest.raises(ValueError, match="pepper"):
        value_hash("x", b"")


def test_sha256_hex_str_and_bytes() -> None:
    digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert sha256_hex("abc") == digest
    assert sha256_hex(b"abc") == digest


def test_value_hash_lone_surrogate_hides_value() -> None:
    value = "ab\ud800cd"
    with pytest.raises(ValueError, match="UTF-8") as exc:
        value_hash(value, b"p")
    assert "ab" not in str(exc.value)
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__ is True
