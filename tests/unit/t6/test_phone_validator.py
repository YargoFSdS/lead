"""Validação de telefone: testes unitários (spec 06, §5.2, §6 R19 a R21, §8).

Função pura: sem banco, sem rede. Tabelas vêm de `tests/fixtures/t6/phones.py`.
"""

from __future__ import annotations

import inspect

import phonenumbers
import pytest
from phonenumbers import PhoneNumberType

from app.domain.enums import PhoneCheckStatus, PhoneLineType
from app.domain.models import PhoneValidationResult
from app.services.phone_validation.validator import validate_phone
from tests.fixtures.t6.phones import FOREIGN, INVALID, VALID

LINE_BY_NUMBER_TYPE: dict[str, PhoneLineType] = {
    "FIXED_LINE": PhoneLineType.FIXED,
    "MOBILE": PhoneLineType.MOBILE,
    "TOLL_FREE": PhoneLineType.TOLL_FREE,
    "FIXED_LINE_OR_MOBILE": PhoneLineType.UNKNOWN,
    "PREMIUM_RATE": PhoneLineType.UNKNOWN,
    "SHARED_COST": PhoneLineType.UNKNOWN,
    "VOIP": PhoneLineType.UNKNOWN,
    "PERSONAL_NUMBER": PhoneLineType.UNKNOWN,
    "PAGER": PhoneLineType.UNKNOWN,
    "UAN": PhoneLineType.UNKNOWN,
    "VOICEMAIL": PhoneLineType.UNKNOWN,
    "UNKNOWN": PhoneLineType.UNKNOWN,
}

NUMBER_TYPE_MEMBERS = [name for name in vars(PhoneNumberType) if name.isupper()]


@pytest.mark.parametrize(("entrada", "e164", "tipo"), VALID, ids=[v[0] for v in VALID])
def test_valido_vira_format_valid_com_e164_e_tipo(entrada: str, e164: str, tipo: str) -> None:
    resultado = validate_phone(entrada)

    assert resultado.status == PhoneCheckStatus.FORMAT_VALID
    assert resultado.e164 == e164
    assert resultado.line_type == PhoneLineType(tipo)


@pytest.mark.parametrize("entrada", INVALID, ids=[repr(v) for v in INVALID])
def test_invalido_nao_devolve_e164_e_tipo_unknown(entrada: str) -> None:
    resultado = validate_phone(entrada)

    assert resultado.status == PhoneCheckStatus.INVALID
    assert resultado.e164 is None
    assert resultado.line_type == PhoneLineType.UNKNOWN


def test_outro_pais_fica_unknown_com_e164_preservado() -> None:
    entrada, e164 = FOREIGN

    resultado = validate_phone(entrada)

    assert resultado.status == PhoneCheckStatus.UNKNOWN
    assert resultado.e164 == e164
    assert resultado.line_type == PhoneLineType.UNKNOWN


def test_os_membros_de_phone_number_type_estao_todos_mapeados() -> None:
    # Se a biblioteca ganhar um membro novo, este teste força a decisão de R21.
    assert set(NUMBER_TYPE_MEMBERS) == set(LINE_BY_NUMBER_TYPE)


@pytest.mark.parametrize("membro", NUMBER_TYPE_MEMBERS)
def test_tipo_da_biblioteca_mapeia_para_tipo_de_linha_conforme_r21(
    membro: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    valor_do_membro = getattr(PhoneNumberType, membro)
    monkeypatch.setattr(phonenumbers, "number_type", lambda _numobj: valor_do_membro)

    resultado = validate_phone("(11) 3333-4444")

    assert resultado.status == PhoneCheckStatus.FORMAT_VALID
    assert resultado.line_type == LINE_BY_NUMBER_TYPE[membro]


@pytest.mark.parametrize(
    "entrada",
    ["", "   ", "+", "x" * 500, "\x00"],
    ids=["vazio", "espacos", "mais", "500_caracteres", "nulo"],
)
def test_nunca_levanta_e_sempre_devolve_resultado(entrada: str) -> None:
    resultado = validate_phone(entrada)

    assert isinstance(resultado, PhoneValidationResult)


@pytest.mark.parametrize(("entrada", "e164", "tipo"), VALID, ids=[v[0] for v in VALID])
def test_validar_o_e164_de_novo_e_idempotente(entrada: str, e164: str, tipo: str) -> None:
    primeira = validate_phone(entrada)
    segunda = validate_phone(primeira.e164 or "")

    assert segunda.e164 == primeira.e164 == e164
    assert segunda.status == primeira.status
    assert segunda.line_type == primeira.line_type


def test_resultado_e_o_modelo_do_dominio() -> None:
    assert isinstance(validate_phone("(11) 3333-4444"), PhoneValidationResult)


def test_modelo_nao_tem_campo_de_linha_ativa_titularidade_operadora_ou_aplicativo() -> None:
    proibidos = ("active", "carrier", "owner", "whatsapp")
    campos = PhoneValidationResult.model_fields

    for nome in campos:
        assert not any(p in nome.lower() for p in proibidos), nome


def test_assinatura_tem_um_unico_parametro_raw() -> None:
    parametros = list(inspect.signature(validate_phone).parameters)

    assert parametros == ["raw"]
