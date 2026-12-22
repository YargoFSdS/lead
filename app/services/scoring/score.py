"""Score do contato (T5). Spec 05, §6.3 (R12–R21).

`score_breakdown` é a implementação pura. `score_contact` segue stub da Fase 0 até a T5-13.
"""

from typing import Final

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EmailCheckStatus,
    IdentityBasis,
    PhoneCheckStatus,
)
from app.domain.models import ContactScoreInput
from app.services.scoring.model import SCORE_VERSION, ContactScore, ScoreCap, ZeroReason

# R13: identidade forte (0 a 30).
_IDENTITY_POINTS: Final[dict[IdentityBasis, int]] = {
    IdentityBasis.CNPJ_EXACT: 30,
    IdentityBasis.HUMAN_REVIEW: 30,
    IdentityBasis.IMPORTED: 30,
    IdentityBasis.CNPJ_ROOT: 25,
    IdentityBasis.TWO_SIGNALS: 20,
    IdentityBasis.LLM_CORROBORATED: 15,
    IdentityBasis.NONE: 0,
}

# R14: publicação por origem (ADR-0005). Origem SITE depende de publicação no domínio da empresa.
_SITE_PUBLISHED_ON_COMPANY_DOMAIN: Final = 30
_SITE_PUBLISHED_ELSEWHERE: Final = 20
_IMPORT_PUBLICATION: Final = 20
_REGISTRY_PUBLICATION: Final = 15
_LOOKS_PERSONAL_PENALTY: Final = 10

# R15: entregabilidade (0 a 25). Estados inválidos pontuam 0 e aplicam o teto (R19).
_EMAIL_DELIVERABILITY: Final[dict[EmailCheckStatus, int]] = {
    EmailCheckStatus.DELIVERABLE: 25,
    EmailCheckStatus.CATCH_ALL: 10,
    EmailCheckStatus.UNKNOWN: 5,
    EmailCheckStatus.NOT_CHECKED: 0,
    EmailCheckStatus.TEMPORARY_ERROR: 0,
    EmailCheckStatus.UNDELIVERABLE: 0,
    EmailCheckStatus.SYNTAX_INVALID: 0,
    EmailCheckStatus.DOMAIN_INVALID: 0,
}
_EMAIL_INVALID_STATES: Final = frozenset(
    {
        EmailCheckStatus.UNDELIVERABLE,
        EmailCheckStatus.SYNTAX_INVALID,
        EmailCheckStatus.DOMAIN_INVALID,
    }
)
_PHONE_DELIVERABILITY: Final[dict[PhoneCheckStatus, int]] = {
    PhoneCheckStatus.FORMAT_VALID: 15,
    PhoneCheckStatus.UNKNOWN: 5,
    PhoneCheckStatus.INVALID: 0,
}

# R16: departamento evidenciado (0 a 15).
_DEPARTMENT_CONFIDENCE_THRESHOLD: Final = 0.70
_SPECIFIC_CONFIDENT_POINTS: Final = 15
_SPECIFIC_UNCERTAIN_POINTS: Final = 8
_GENERAL_POINTS: Final = 8

# R19: teto para verificação válida com resultado inválido.
_INVALID_CHECK_CEILING: Final = 25


def score_contact(data: ContactScoreInput) -> int:
    raise NotImplementedError("T5: score_contact")


def score_breakdown(data: ContactScoreInput) -> ContactScore:
    if data.suppressed:  # R17: suprimido prevalece sobre tudo
        return _zero(ZeroReason.SUPPRESSED)
    if data.origin is None or (data.origin is ContactOrigin.SITE and not data.has_evidence):
        return _zero(ZeroReason.NO_ORIGIN)  # R18

    identity = _IDENTITY_POINTS[data.identity_basis]
    publication = _publication(data)
    deliverability, invalid = _deliverability(data)
    department = _department(data)
    soma = identity + publication + deliverability + department

    if invalid:  # R19
        return ContactScore(
            total=min(soma, _INVALID_CHECK_CEILING),
            identity=identity,
            publication=publication,
            deliverability=deliverability,
            department=department,
            zero_reason=None,
            cap=ScoreCap.INVALID_CHECK,
            version=SCORE_VERSION,
        )
    return ContactScore(
        total=soma,
        identity=identity,
        publication=publication,
        deliverability=deliverability,
        department=department,
        zero_reason=None,
        cap=None,
        version=SCORE_VERSION,
    )


def _zero(reason: ZeroReason) -> ContactScore:
    return ContactScore(
        total=0,
        identity=0,
        publication=0,
        deliverability=0,
        department=0,
        zero_reason=reason,
        cap=None,
        version=SCORE_VERSION,
    )


def _publication(data: ContactScoreInput) -> int:
    if data.origin is ContactOrigin.SITE:
        base = (
            _SITE_PUBLISHED_ON_COMPANY_DOMAIN
            if data.published_on_company_domain
            else _SITE_PUBLISHED_ELSEWHERE
        )
    elif data.origin is ContactOrigin.IMPORT:
        base = _IMPORT_PUBLICATION
    else:
        base = _REGISTRY_PUBLICATION
    if data.looks_personal:
        return max(0, base - _LOOKS_PERSONAL_PENALTY)
    return base


def _deliverability(data: ContactScoreInput) -> tuple[int, bool]:
    """Devolve (pontos, estado inválido com verificação válida). R12 e R15."""
    status = data.check_status
    if status is None:
        return 0, False
    expires = data.check_expires_at
    if expires is not None and expires <= data.now:  # vencida: 0 e sem teto
        return 0, False
    if data.contact_type is ContactType.EMAIL:
        if not isinstance(status, EmailCheckStatus):  # estado de telefone em e-mail: 0
            return 0, False
        return _EMAIL_DELIVERABILITY[status], status in _EMAIL_INVALID_STATES
    if not isinstance(status, PhoneCheckStatus):  # estado de e-mail em telefone: 0
        return 0, False
    return _PHONE_DELIVERABILITY[status], status is PhoneCheckStatus.INVALID


def _department(data: ContactScoreInput) -> int:
    if data.department is Department.UNKNOWN:
        return 0
    if data.department is Department.GENERAL:
        return _GENERAL_POINTS
    confidence = data.department_confidence
    if not 0.0 <= confidence <= 1.0:  # R20: NaN e faixa inválida valem 0.0
        confidence = 0.0
    if confidence >= _DEPARTMENT_CONFIDENCE_THRESHOLD:
        return _SPECIFIC_CONFIDENT_POINTS
    return _SPECIFIC_UNCERTAIN_POINTS
