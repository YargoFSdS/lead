"""Sintaxe de e-mail (spec 06 §5.3 syntax.py, §6 R7 e R8, §8 test_email_syntax.py)."""

from __future__ import annotations

import dataclasses

import pytest

from app.services.email_validation.syntax import EmailSyntax, check_syntax


@pytest.mark.parametrize(
    ("value", "ascii_domain"),
    [
        ("Contato@Exemplo.Example", "exemplo.example"),
        ("contato@exãmplo.example", "xn--exmplo-4ta.example"),
    ],
)
def test_sintaxe_valida_devolve_dominio_ascii(value: str, ascii_domain: str) -> None:
    result = check_syntax(value)

    assert result == EmailSyntax(valid=True, ascii_domain=ascii_domain)


@pytest.mark.parametrize(
    "value",
    [
        "sem-arroba",
        "contato@exemplo",
        "contato@exemplo..example",
        "a b@exemplo.example",
        "",
        "@exemplo.example",
        "contato@",
        "x" * 65 + "@exemplo.example",
    ],
)
def test_sintaxe_invalida_nao_tem_dominio(value: str) -> None:
    result = check_syntax(value)

    assert result.valid is False
    assert result.ascii_domain is None


@pytest.mark.parametrize("value", ["\x00", "x" * 500])
def test_check_syntax_nunca_levanta(value: str) -> None:
    result = check_syntax(value)

    assert result.valid is False
    assert result.ascii_domain is None


def test_check_syntax_nao_faz_dns() -> None:
    # Os testes unitários rodam com socket bloqueado: se houvesse DNS, este teste falharia.
    result = check_syntax("contato@exemplo.example")

    assert result == EmailSyntax(valid=True, ascii_domain="exemplo.example")


def test_email_syntax_e_imutavel() -> None:
    result = check_syntax("contato@exemplo.example")

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.valid = False  # type: ignore[misc]
