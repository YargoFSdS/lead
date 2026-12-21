"""Domínio (R3): FQDN canônico e domínio registrável, sem rede."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core import normalize
from app.core.normalize import normalize_fqdn, registrable_domain


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.Empresa.com.br/contato", "empresa.com.br"),
        ("WWW.EMPRESA.EXAMPLE.", "empresa.example"),
        ("www.www.empresa.example", "empresa.example"),
        ("https://WWW.www.Empresa.com.br/", "empresa.com.br"),
        ("http://user:senha@empresa.example:8080/", "empresa.example"),
        ("açúcar.com.br", "xn--acar-0oa8i.com.br"),
        ("EMPRESA.COM.BR", "empresa.com.br"),
        ("empresa.com.br/contato", "empresa.com.br"),
        ("HTTPS://Empresa.Example", "empresa.example"),
        ("  loja.empresa.com.br ", "loja.empresa.com.br"),
    ],
)
def test_normalize_fqdn_valid(raw: str, expected: str) -> None:
    assert normalize_fqdn(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "localhost",
        "192.168.0.1",
        "http://[::1]/",
        "com.br",
        "empresa",
        "ftp://empresa.example/arquivo",
        "",
        "   ",
        "a_b.example",
        ("a" * 64) + ".example",
        "www.com.br",
    ],
)
def test_normalize_fqdn_invalid(raw: str) -> None:
    assert normalize_fqdn(raw) is None


def test_registrable_domain() -> None:
    assert registrable_domain("loja.empresa.com.br") == "empresa.com.br"
    assert registrable_domain("a.blogspot.com") == "blogspot.com"
    assert registrable_domain("localhost") is None


def test_extractor_never_touches_network_or_disk() -> None:
    extractor = normalize._EXTRACTOR
    assert tuple(extractor.suffix_list_urls) == ()
    assert extractor._cache.enabled is False  # cache_dir=None desliga o cache em disco
    assert extractor.include_psl_private_domains is False


@given(st.text(max_size=40))
def test_normalize_fqdn_is_idempotent(raw: str) -> None:
    first = normalize_fqdn(raw)
    if first is not None:
        assert normalize_fqdn(first) == first


def test_normalize_fqdn_idempotente_exemplo_fixo() -> None:
    once = normalize_fqdn("www.www.empresa.example")
    assert once == "empresa.example"
    assert normalize_fqdn(once) == once
