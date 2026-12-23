"""Etapa REGISTRY (spec 02 Parte I, R12 e R13; Parte II R12). Sem custo: só lê o banco.

O stub `PassThroughHandler` continua ligado em `build_handler` até a T2-13.
"""

from __future__ import annotations

from app.core.errors import PermanentError
from app.core.logging import get_logger
from app.domain.deps import Deps
from app.domain.enums import ContactType, Eligibility, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories import registry as registry_repo
from app.services._stub import PassThroughHandler
from app.services.registry import queries
from app.services.registry.status import decide_eligibility

_log = get_logger(__name__)

REGISTRY_COMPANY_NOT_FOUND = "REGISTRY_COMPANY_NOT_FOUND"  # decisão D5 do plano T2 (sem custo)

_CONTACT_COUNTERS: tuple[tuple[ContactType, str], ...] = (
    (ContactType.EMAIL, "registry.contacts_email"),
    (ContactType.PHONE, "registry.contacts_phone"),
)


def build_handler(deps: Deps) -> StepHandler:
    return PassThroughHandler(Step.REGISTRY, deps)


class RegistryStepHandler:
    """Handler real da etapa REGISTRY (spec 02 Parte I, R12)."""

    step: Step = Step.REGISTRY

    def __init__(self, deps: Deps) -> None:
        self.deps = deps

    async def handle(self, ctx: StepContext) -> StepResult:
        async with self.deps.session_factory() as session, session.begin():
            company = await companies_repo.get_company(session, ctx.company_id)
            if company is None:
                raise PermanentError("", error_code=REGISTRY_COMPANY_NOT_FOUND)
            record = await registry_repo.get_registry_record(session, company.cnpj)
            decision = decide_eligibility(
                record.status if record is not None else None,
                company_created_at=company.created_at,
                last_load_at=await queries.last_load_at(session),
            )
            eligibility = decision.eligibility
            if eligibility is None or decision.error_code is not None:
                raise PermanentError("", error_code=decision.error_code)

            if company.eligibility != eligibility:
                await companies_repo.set_eligibility(
                    session, company.id, eligibility, now=self.deps.clock.now()
                )
                outcome = StepOutcome.DONE
            else:
                outcome = StepOutcome.SKIPPED

            counters: dict[str, int] = {}
            if decision.counter is not None:
                counters[decision.counter] = 1

            contagens: dict[ContactType, int] = {}
            if eligibility is Eligibility.ELIGIBLE:
                contagens = await queries.count_registry_contacts(session, company.id)
                for tipo, chave in _CONTACT_COUNTERS:
                    if contagens.get(tipo, 0) > 0:
                        counters[chave] = contagens[tipo]

            is_head_mismatch = record is not None and record.is_head != company.is_head

        _log.info(
            "registry.step.decided",
            extra={
                "company_id": str(company.id),
                "eligibility": eligibility.value,
                "outcome": outcome.value,
                "next_step": decision.next_step.value if decision.next_step else None,
                "is_head_mismatch": is_head_mismatch,
                "contacts_email": contagens.get(ContactType.EMAIL, 0),
                "contacts_phone": contagens.get(ContactType.PHONE, 0),
            },
        )
        return StepResult(outcome=outcome, next_step=decision.next_step, counters=counters)
