"""Supressão: serviço de supressão (R23 a R25) e fábrica do verificador (spec 00, §5.9)."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.normalize import normalize_email, normalize_phone_br
from app.core.settings import Settings
from app.domain.deps import Deps
from app.domain.enums import ContactType, SuppressionReason
from app.domain.ports import SuppressionChecker
from app.repositories import suppression as suppression_repo
from app.repositories.types import SuppressionOutcome
from app.services.compliance.checker import PostgresSuppressionChecker

logger = logging.getLogger(__name__)


def build_suppression_checker(
    settings: Settings, *, session_factory: async_sessionmaker[AsyncSession]
) -> SuppressionChecker:
    return PostgresSuppressionChecker(session_factory, pepper=settings.pepper)


class InvalidContactValue(ValueError):
    """Valor de contato não normalizável; a mensagem é fixa e nunca contém o valor."""

    def __init__(self) -> None:
        super().__init__("valor de contato inválido")


def _normalize(contact_type: ContactType, raw_value: str) -> str:
    if contact_type == ContactType.EMAIL:
        normalized = normalize_email(raw_value)
    else:
        normalized = normalize_phone_br(raw_value)
        if normalized is not None and sum(c.isdigit() for c in normalized) < 10:
            normalized = None
    if normalized is None:
        raise InvalidContactValue
    return normalized


async def suppress_contact(
    deps: Deps, *, contact_type: ContactType, raw_value: str, reason: SuppressionReason
) -> SuppressionOutcome:
    """Normaliza e registra a supressão numa transação curta (R23). Não loga o valor."""
    normalized = _normalize(contact_type, raw_value)
    try:
        async with deps.session_factory() as session, session.begin():
            outcome = await suppression_repo.add_suppression(
                session,
                contact_type=contact_type,
                normalized_value=normalized,
                reason=reason,
                pepper=deps.settings.pepper,
                now=deps.clock.now(),
            )
    except ValueError:
        raise InvalidContactValue from None
    logger.info(
        "suppression.applied",
        extra={
            "contact_type": contact_type.value,
            "reason": reason.value,
            "already_suppressed": not outcome.created,
            "contacts_deleted": outcome.contacts_deleted,
            "checks_deleted": outcome.checks_deleted,
            "evidence_deleted": outcome.evidence_deleted,
            "evidence_redacted": outcome.evidence_redacted,
        },
    )
    return outcome
