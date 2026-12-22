"""Decisões puras da validação gratuita de e-mail (spec 06, §5.3; regras R10, R11 e R13).

Funções puras: recebem tudo por parâmetro, sem banco, sem rede e sem relógio.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core.hashing import value_hash
from app.core.logging import get_logger
from app.domain.deps import Deps
from app.domain.enums import ContactType, EmailCheckStatus, MxStatus
from app.repositories.domains import (
    get_domain_by_fqdn,
    get_or_create_domain,
    set_catch_all,
    set_dns_result,
)
from app.repositories.models import ContactCheckRow, ContactRow
from app.services.email_validation.syntax import EmailSyntax, check_syntax

_log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class FreeDecision:
    status: EmailCheckStatus  # SYNTAX_INVALID | DOMAIN_INVALID | NOT_CHECKED | TEMPORARY_ERROR
    stage: str  # "syntax" | "domain" | "free_passed" | "dns"
    reason: str | None  # "null_mx" | "no_mx" | None


@dataclass(frozen=True, slots=True)
class ContactValue:
    type: ContactType
    normalized_value: str
    value_hash: str
    ascii_domain: str | None  # só e-mail de sintaxe válida; None para telefone e e-mail inválido
    syntax_valid: bool  # True para telefone


def decide_free_status(syntax: EmailSyntax, mx: MxStatus | None) -> FreeDecision:
    """R7 a R9: tabela de decisão da fase gratuita (sem consulta, sem I/O)."""
    if not syntax.valid:
        return FreeDecision(EmailCheckStatus.SYNTAX_INVALID, "syntax", None)
    if mx is None or mx == MxStatus.NOT_CHECKED:
        raise ValueError("MX do domínio tem de ser resolvido antes da decisão")
    if mx == MxStatus.NULL_MX:
        return FreeDecision(EmailCheckStatus.DOMAIN_INVALID, "domain", "null_mx")
    if mx == MxStatus.NO_MX:
        return FreeDecision(EmailCheckStatus.DOMAIN_INVALID, "domain", "no_mx")
    if mx in (MxStatus.HAS_MX, MxStatus.IMPLICIT_MX):
        return FreeDecision(EmailCheckStatus.NOT_CHECKED, "free_passed", None)
    if mx == MxStatus.TEMPORARY_ERROR:
        return FreeDecision(EmailCheckStatus.TEMPORARY_ERROR, "dns", None)
    raise ValueError(f"estado de MX desconhecido: {mx}")


def collect_values(contacts: Sequence[ContactRow], pepper: bytes) -> list[ContactValue]:
    """Deduplica por (tipo, value_hash) e ordena: EMAIL antes de PHONE, por domínio e valor."""
    by_key: dict[tuple[ContactType, str], ContactValue] = {}
    for contact in contacts:
        digest = value_hash(contact.normalized_value, pepper)
        key = (contact.type, digest)
        if key in by_key:
            continue
        if contact.type == ContactType.EMAIL:
            syntax = check_syntax(contact.normalized_value)
            by_key[key] = ContactValue(
                type=ContactType.EMAIL,
                normalized_value=contact.normalized_value,
                value_hash=digest,
                ascii_domain=syntax.ascii_domain if syntax.valid else None,
                syntax_valid=syntax.valid,
            )
        else:
            by_key[key] = ContactValue(
                type=contact.type,
                normalized_value=contact.normalized_value,
                value_hash=digest,
                ascii_domain=None,
                syntax_valid=True,
            )
    return sorted(
        by_key.values(),
        key=lambda v: (v.type.value, v.ascii_domain or "", v.normalized_value),
    )


def is_mx_state_usable(
    mx_status: MxStatus,
    checked_at: datetime | None,
    now: datetime,
    ttl_days: int,
) -> bool:
    """R10: estado de MX aproveitável dentro do TTL do domínio."""
    if mx_status in (MxStatus.NOT_CHECKED, MxStatus.TEMPORARY_ERROR):
        return False
    if checked_at is None:
        return False
    return checked_at + timedelta(days=ttl_days) > now


def email_check_expiry(status: EmailCheckStatus, now: datetime, ttl_days: int) -> datetime:
    """R11: validade gravada para um e-mail. TEMPORARY_ERROR nasce expirado."""
    if status == EmailCheckStatus.TEMPORARY_ERROR:
        return now
    return now + timedelta(days=ttl_days)


def is_fresh(check: ContactCheckRow | None, now: datetime) -> bool:
    """R11: verificação fresca quando não há validade ou ela ainda não passou."""
    if check is None:
        return False
    if check.expires_at is None:
        return True
    return check.expires_at > now


def is_paid_eligible(check: ContactCheckRow | None, now: datetime) -> bool:
    """R13: elegibilidade para a fase paga."""
    if check is None:
        return False
    stage = check.metadata_minimized.get("stage")
    if check.status == EmailCheckStatus.NOT_CHECKED:
        return stage == "free_passed" and is_fresh(check, now)
    if check.status == EmailCheckStatus.TEMPORARY_ERROR:
        return stage == "provider"
    return False


async def resolve_domain_mx(deps: Deps, ascii_domain: str, memo: dict[str, MxStatus]) -> MxStatus:
    """R10: estado de MX do domínio, consultando o DNS no máximo uma vez por domínio.

    Três passos: memo da execução; estado aproveitável no banco (transação curta); senão,
    fora de transação, `exclusive` por domínio, releitura, consulta e gravação (transação curta).
    `TEMPORARY_ERROR` não é gravado; entra só no memo (P7).
    """
    if ascii_domain in memo:
        return memo[ascii_domain]
    now = deps.clock.now()
    ttl_days = deps.settings.domain_ttl_days
    try:
        async with deps.session_factory() as session, session.begin():
            domain = await get_or_create_domain(session, ascii_domain)
            if is_mx_state_usable(domain.mx_status, domain.checked_at, now, ttl_days):
                memo[ascii_domain] = domain.mx_status
                return domain.mx_status
            domain_id = domain.id
    except ValueError:  # nome recusado por normalize_fqdn: não há o que consultar
        return MxStatus.NO_MX

    async with deps.rate_limits.exclusive(f"dns:{domain_id}"):
        async with deps.session_factory() as session, session.begin():
            reread = await get_domain_by_fqdn(session, ascii_domain)
        if reread is not None and is_mx_state_usable(
            reread.mx_status, reread.checked_at, now, ttl_days
        ):
            memo[ascii_domain] = reread.mx_status
            return reread.mx_status

        resolution = await deps.dns.resolve_mx(ascii_domain)
        status = resolution.status
        _log.info("t6.mx.lookup", extra={"domain": ascii_domain, "mx_status": status.value})
        memo[ascii_domain] = status
        if status != MxStatus.TEMPORARY_ERROR:
            async with deps.session_factory() as session, session.begin():
                await set_dns_result(session, domain_id, mx_status=status, now=now)
                await set_catch_all(session, domain_id, None)
        return status
