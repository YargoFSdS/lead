"""Núcleo por valor da etapa VALIDATE_PAID (spec 06, §5.4 e §6, R11 a R17). Esqueleto da T6-08."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.core.errors import AppError, BudgetExceededError, PermanentError, RetryableError
from app.core.logging import get_logger
from app.domain.constants import OPERATION_VERIFY
from app.domain.deps import Deps
from app.domain.enums import ContactType, EmailCheckStatus
from app.domain.models import StepContext
from app.repositories.contacts import get_contact_checks, upsert_contact_check
from app.repositories.domains import get_domain_by_fqdn, get_or_create_domain, set_catch_all
from app.repositories.types import ContactCheckUpsert
from app.services.email_validation.free_checks import (
    email_check_expiry,
    is_mx_state_usable,
    is_paid_eligible,
)

if TYPE_CHECKING:
    from app.services.email_validation.free_checks import ContactValue

_log = get_logger(__name__)

# R16: estados que o provedor pode devolver e que são gravados.
PROVIDER_STATES: frozenset[EmailCheckStatus] = frozenset(
    {
        EmailCheckStatus.DELIVERABLE,
        EmailCheckStatus.UNDELIVERABLE,
        EmailCheckStatus.CATCH_ALL,
        EmailCheckStatus.UNKNOWN,
        EmailCheckStatus.TEMPORARY_ERROR,
    }
)


class _SuppressedBeforeCall(Exception):
    """Interna (M4): supressão vista dentro do limitador, antes de `verify`; libera a reserva."""


@dataclass(slots=True)
class PaidRun:
    """Estado de uma execução de `handle`."""

    counters: Counter[str] = field(default_factory=Counter)
    catch_all_domains: set[str] = field(default_factory=set)


async def verify_value(deps: Deps, ctx: StepContext, value: ContactValue, run: PaidRun) -> None:
    """R11 a R16 para um e-mail: exclusão por valor, releitura, supressão, catch-all, cobrança e
    gravação."""
    key = (ContactType.EMAIL, value.value_hash)
    async with deps.rate_limits.exclusive(f"verify:EMAIL:{value.value_hash}"):
        now = deps.clock.now()
        async with deps.session_factory() as session, session.begin():
            check = (await get_contact_checks(session, [key])).get(key)
        if not is_paid_eligible(check, now):
            return
        if await deps.suppression.is_suppressed(ContactType.EMAIL, value.normalized_value):
            run.counters["email.suppressed_skipped"] += 1
            return

        domain = value.ascii_domain
        if domain is not None and await _catch_all_conhecido(deps, domain, run):
            # R14: atalho sem chamada e sem cobrança; a marca do domínio já vale.
            cache: dict[str, str | int | float | bool] = {"stage": "domain_cache"}
            cached = ContactCheckUpsert(
                type=ContactType.EMAIL,
                normalized_value=value.normalized_value,
                status=EmailCheckStatus.CATCH_ALL,
                provider=deps.email_verifier.name,
                expires_at=email_check_expiry(
                    EmailCheckStatus.CATCH_ALL, deps.clock.now(), deps.settings.email_check_ttl_days
                ),
                metadata_minimized=cache,
            )
            if await _grava_verificacao(deps, cached):
                run.counters["email.status.catch_all"] += 1
                run.counters["email.catch_all_cached"] += 1
            else:
                await _gravacao_recusada(deps, ctx, value, run)
            return

        name = deps.email_verifier.name
        try:
            async with deps.budget.charge(
                job_id=ctx.job_id, provider=name, operation=OPERATION_VERIFY, units=1
            ):
                async with deps.rate_limits.provider(name):
                    # M4: reconferência imediatamente antes da chamada paga. A falha do verificador
                    # de supressão propaga (falha fechada); a saída por exceção libera a reserva.
                    if await deps.suppression.is_suppressed(
                        ContactType.EMAIL, value.normalized_value
                    ):
                        raise _SuppressedBeforeCall
                    result = await deps.email_verifier.verify(value.normalized_value)
                if result.status not in PROVIDER_STATES:
                    raise PermanentError(
                        "bad verifier result", error_code="EMAIL_VERIFIER_BAD_RESULT"
                    )
        except _SuppressedBeforeCall:
            run.counters["email.suppressed_skipped"] += 1
            return
        except AppError as e:
            # R17: a reserva já foi liberada ao sair do bloco; só erros retentáveis viram linha.
            if e.retryable and not isinstance(e, BudgetExceededError):
                # O adiamento vem antes da gravação: se ela falhar, o provedor continua adiado.
                if e.retry_after_seconds is not None:
                    deps.rate_limits.defer_provider(name, e.retry_after_seconds)
                await _grava_erro_temporario(deps, ctx, value, run, e.code)
            raise

        if result.status == EmailCheckStatus.CATCH_ALL and domain is not None:
            # R14: a marca é fato do domínio; vale para os demais endereços desta execução.
            run.catch_all_domains.add(domain)
            await _marca_catch_all(deps, domain)

        metadata: dict[str, str | int | float | bool] = {"stage": "provider"}
        reason = result.metadata_minimized.get("reason")
        if reason is not None:
            metadata["reason"] = reason
        data = ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=value.normalized_value,
            status=result.status,
            provider=result.provider,
            expires_at=email_check_expiry(
                result.status, deps.clock.now(), deps.settings.email_check_ttl_days
            ),
            metadata_minimized=metadata,
        )
        if await _grava_verificacao(deps, data):
            run.counters[f"email.status.{result.status.value.lower()}"] += 1
        else:
            await _gravacao_recusada(deps, ctx, value, run)
        if result.status == EmailCheckStatus.TEMPORARY_ERROR:
            raise RetryableError("verifier temporary error", error_code="EMAIL_VERIFIER_TEMPORARY")


async def _catch_all_conhecido(deps: Deps, ascii_domain: str, run: PaidRun) -> bool:
    """R14: marca de catch-all usável. Caso (a): o provedor já a declarou nesta execução.
    Caso (b): a linha do domínio tem `catch_all` verdadeiro e estado de MX dentro da validade."""
    if ascii_domain in run.catch_all_domains:
        return True
    async with deps.session_factory() as session, session.begin():
        dominio = await get_domain_by_fqdn(session, ascii_domain)
    return (
        dominio is not None
        and dominio.catch_all is True
        and is_mx_state_usable(
            dominio.mx_status,
            dominio.checked_at,
            deps.clock.now(),
            deps.settings.domain_ttl_days,
        )
    )


async def _marca_catch_all(deps: Deps, ascii_domain: str) -> None:
    """R14: grava a marca em transação curta, logo depois da resposta `CATCH_ALL`."""
    async with deps.session_factory() as session, session.begin():
        dominio = await get_or_create_domain(session, ascii_domain)
        await set_catch_all(session, dominio.id, True)


async def _grava_verificacao(deps: Deps, data: ContactCheckUpsert) -> bool:
    """R16: gravação em transação curta própria; `False` se o valor está suprimido."""
    async with deps.session_factory() as session, session.begin():
        return await upsert_contact_check(
            session, data, pepper=deps.settings.pepper, now=deps.clock.now()
        )


async def _grava_erro_temporario(
    deps: Deps, ctx: StepContext, value: ContactValue, run: PaidRun, reason: str
) -> None:
    """R17: linha `TEMPORARY_ERROR` que nasce expirada, depois da liberação da reserva."""
    now = deps.clock.now()
    data = ContactCheckUpsert(
        type=ContactType.EMAIL,
        normalized_value=value.normalized_value,
        status=EmailCheckStatus.TEMPORARY_ERROR,
        provider=deps.email_verifier.name,
        expires_at=email_check_expiry(
            EmailCheckStatus.TEMPORARY_ERROR, now, deps.settings.email_check_ttl_days
        ),
        metadata_minimized={"stage": "provider", "reason": reason},
    )
    if not await _grava_verificacao(deps, data):
        await _gravacao_recusada(deps, ctx, value, run)


async def _gravacao_recusada(
    deps: Deps, ctx: StepContext, value: ContactValue, run: PaidRun
) -> None:
    """R16 (D6-1): gravação recusada depois da chamada; não é defeito e não levanta."""
    if await deps.suppression.is_suppressed(ContactType.EMAIL, value.normalized_value):
        run.counters["email.suppressed_skipped"] += 1
    _log.warning(
        "t6.paid.write_skipped",
        extra={
            "job_id": str(ctx.job_id),
            "company_id": str(ctx.company_id),
            "value_hash8": value.value_hash[:8],
        },
    )
