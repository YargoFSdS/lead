"""Validação de telefone (spec 06, R19 a R21): cenários puros, ligados por nome (P1).

Só os três cenários sem etapa. Os steps são de uso exclusivo deste arquivo. A
função de teste de cada cenário chama `validate_phone` por meio do step `quando`;
enquanto a T6-05 não entrega a função, o erro vem de `NotImplementedError("T6: validate_phone")`.
"""

from __future__ import annotations

import pytest
from pytest_bdd import parsers, scenario, then, when

from app.domain.models import PhoneValidationResult
from app.services.phone_validation.validator import validate_phone


@pytest.fixture
def telefone() -> dict[str, PhoneValidationResult]:
    """Guarda o resultado de `validate_phone` entre os steps do cenário."""
    return {}


@when(parsers.re(r'o telefone "(?P<valor>[^"]*)" é validado'))
def _quando_telefone_validado(valor: str, telefone: dict[str, PhoneValidationResult]) -> None:
    telefone["resultado"] = validate_phone(valor)


@then(parsers.re(r"o estado do telefone é (?P<estado>\w+)"))
def _entao_estado(estado: str, telefone: dict[str, PhoneValidationResult]) -> None:
    assert telefone["resultado"].status == estado


@then(parsers.re(r'o número em E\.164 é "(?P<e164>[^"]*)"'))
def _entao_e164(e164: str, telefone: dict[str, PhoneValidationResult]) -> None:
    assert telefone["resultado"].e164 == e164


@then(parsers.re(r"nenhum número em E\.164 é devolvido"))
def _entao_sem_e164(telefone: dict[str, PhoneValidationResult]) -> None:
    assert telefone["resultado"].e164 is None


@then(parsers.re(r"o tipo de linha é (?P<tipo>\w+)"))
def _entao_tipo_de_linha(tipo: str, telefone: dict[str, PhoneValidationResult]) -> None:
    assert telefone["resultado"].line_type == tipo


@scenario(
    "t6/validacao_telefone.feature",
    "número brasileiro válido é normalizado e classificado",
)
def test_numero_brasileiro_valido_e_normalizado_e_classificado() -> None:
    """Esquema do cenário com 8 exemplos (R19)."""


@scenario(
    "t6/validacao_telefone.feature",
    "número impossível ou fora do plano de numeração é inválido",
)
def test_numero_impossivel_ou_fora_do_plano_de_numeracao_e_invalido() -> None:
    """Esquema do cenário com 8 exemplos (R20)."""


@scenario(
    "t6/validacao_telefone.feature",
    "número de outro país não é validado contra o plano brasileiro",
)
def test_numero_de_outro_pais_nao_e_validado_contra_o_plano_brasileiro() -> None:
    """Cenário único (R20)."""
