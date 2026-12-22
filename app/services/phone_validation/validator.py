"""Validação de telefone (spec 06, §5.2 e R19 a R21). Função pura: sem I/O, nunca levanta.

Diz só o que o formato e o plano de numeração permitem afirmar. Não diz se a linha está ativa.
"""

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat, PhoneNumberType

from app.domain.enums import PhoneCheckStatus, PhoneLineType
from app.domain.models import PhoneValidationResult

REGION = "BR"
BR_COUNTRY_CODE = 55

_LINE_TYPE_BY_NUMBER_TYPE: dict[int, PhoneLineType] = {
    PhoneNumberType.FIXED_LINE: PhoneLineType.FIXED,
    PhoneNumberType.MOBILE: PhoneLineType.MOBILE,
    PhoneNumberType.TOLL_FREE: PhoneLineType.TOLL_FREE,
}


def _invalid() -> PhoneValidationResult:
    return PhoneValidationResult(
        e164=None, status=PhoneCheckStatus.INVALID, line_type=PhoneLineType.UNKNOWN
    )


def _line_type(numobj: phonenumbers.PhoneNumber) -> PhoneLineType:
    return _LINE_TYPE_BY_NUMBER_TYPE.get(phonenumbers.number_type(numobj), PhoneLineType.UNKNOWN)


def validate_phone(raw: str) -> PhoneValidationResult:
    try:
        numobj = phonenumbers.parse(raw, REGION)
    except NumberParseException:
        return _invalid()

    if not phonenumbers.is_possible_number(numobj):
        return _invalid()

    e164 = phonenumbers.format_number(numobj, PhoneNumberFormat.E164)

    if numobj.country_code != BR_COUNTRY_CODE:
        return PhoneValidationResult(
            e164=e164, status=PhoneCheckStatus.UNKNOWN, line_type=PhoneLineType.UNKNOWN
        )

    if not phonenumbers.is_valid_number_for_region(numobj, REGION):
        return _invalid()

    return PhoneValidationResult(
        e164=e164, status=PhoneCheckStatus.FORMAT_VALID, line_type=_line_type(numobj)
    )
