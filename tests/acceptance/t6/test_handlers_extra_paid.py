"""Testes com banco do handler pago da T6 (spec 06, §5.4 e §6 R11 a R16; plano T6-19).

Funções síncronas: `run` executa os aguardáveis no laço único dos testes. Verificador e orçamento
são dublês (`ScriptedEmailVerifier`, `FakeBudgetGate` com tarifa de teste); nenhuma chamada de rede.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import BudgetExceededError
from app.core.hashing import value_hash
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    Step,
    StepOutcome,
)
from app.domain.models import JobOptions, StepContext, StepResult
from app.repositories import contacts as contacts_repo
from app.repositories.models import CompanyRow
from app.repositories.types import ContactCheckUpsert, ContactUpsert
from app.services.email_validation import paid as paid_module
from app.services.email_validation.paid_handler import ValidatePaidHandler
from tests.acceptance.t6._etapa import gravar_contato, gravar_verificacao, ler_verificacao
from tests.conftest import Fakes
from tests.fixtures.t6.limits import LockingRateLimits
from tests.fixtures.t6.verifier import ScriptedEmailVerifier

Run = Callable[[Awaitable[Any]], Any]
MakeCompany = Callable[..., CompanyRow]

EMAIL_A = "a@exemplo.example"
EMAIL_B = "b@exemplo.example"


class _Cenario:
    """Empresa com e-mails que passaram pela fase gratuita; roda o handler pago."""

    def __init__(
        self, deps: Deps, session: AsyncSession, run: Run, make_company: MakeCompany
    ) -> None:
        self.deps = deps
        self.session = session
        self.run = run
        self.company_id = make_company().id
        self.job_id = uuid.uuid4()

    def contato(self, valor: str, origem: ContactOrigin = ContactOrigin.IMPORT) -> None:
        gravar_contato(
            self.deps,
            self.session,
            self.run,
            ContactUpsert(
                type=ContactType.EMAIL,
                normalized_value=valor,
                origin=origem,
                company_id=self.company_id,
            ),
        )

    def verificacao(
        self,
        valor: str,
        status: EmailCheckStatus = EmailCheckStatus.NOT_CHECKED,
        *,
        stage: str = "free_passed",
        provider: str = "local",
        expira_em_dias: int | None = 90,
    ) -> None:
        agora = self.deps.clock.now()
        expires = None if expira_em_dias is None else agora + timedelta(days=expira_em_dias)
        gravar_verificacao(
            self.deps,
            self.session,
            self.run,
            ContactCheckUpsert(
                type=ContactType.EMAIL,
                normalized_value=valor,
                status=status,
                provider=provider,
                expires_at=expires,
                metadata_minimized={"stage": stage},
            ),
            agora,
        )

    def pronto(self, *valores: str) -> None:
        for valor in valores:
            self.contato(valor)
            self.verificacao(valor)

    def linha(self, valor: str) -> Any:
        return ler_verificacao(self.deps, self.session, self.run, ContactType.EMAIL, valor)

    def contexto(self, *, habilitada: bool = True) -> StepContext:
        return StepContext(
            job_id=self.job_id,
            job_item_id=uuid.uuid4(),
            company_id=self.company_id,
            step=Step.VALIDATE_PAID,
            options=JobOptions(email_verification_enabled=habilitada),
            attempt=1,
        )

    def roda(self, *, habilitada: bool = True, deps: Deps | None = None) -> StepResult:
        handler = ValidatePaidHandler(deps or self.deps)
        resultado: StepResult = self.run(handler.handle(self.contexto(habilitada=habilitada)))
        return resultado


@pytest.fixture
def cenario(deps: Deps, db_session: AsyncSession, run: Run, make_company: MakeCompany) -> _Cenario:
    return _Cenario(deps, db_session, run, make_company)


@pytest.fixture
def verificador(fakes: Fakes) -> ScriptedEmailVerifier:
    assert isinstance(fakes.email_verifier, ScriptedEmailVerifier)
    return fakes.email_verifier


@pytest.fixture(autouse=True)
def _toda_cobranca_liquidada(fakes: Fakes) -> Any:
    yield
    assert all(c.settled for c in fakes.budget.charges)


def test_opcao_desligada_nao_gasta_nada(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)

    resultado = cenario.roda(habilitada=False)

    assert resultado.outcome == StepOutcome.SKIPPED
    assert resultado.next_step is None
    assert verificador.calls == []
    assert fakes.budget.charges == []


def test_sem_elegiveis_ou_so_telefone_e_skipped(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, db_session: AsyncSession, run: Run
) -> None:
    sem_elegivel = cenario.roda()
    assert sem_elegivel.outcome == StepOutcome.SKIPPED
    assert sem_elegivel.next_step is None

    gravar_contato(
        cenario.deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.PHONE,
            normalized_value="+551133334444",
            origin=ContactOrigin.IMPORT,
            company_id=cenario.company_id,
        ),
    )
    so_telefone = cenario.roda()

    assert so_telefone.outcome == StepOutcome.SKIPPED
    assert so_telefone.next_step is None
    assert verificador.calls == []


def test_ordem_das_operacoes_e_gravacao(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    deps: Deps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eventos: list[str] = []
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)

    class Supressao:
        async def is_suppressed(self, tipo: ContactType, valor: str) -> bool:
            eventos.append("is_suppressed")
            return await fakes.suppression.is_suppressed(tipo, valor)

    class Limites:
        def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
            eventos.append(f"exclusive:{key}")
            return fakes.rate_limits.exclusive(key)

        def provider(self, provider: str) -> AbstractAsyncContextManager[None]:
            eventos.append(f"provider:{provider}")
            return fakes.rate_limits.provider(provider)

    class Orcamento:
        @asynccontextmanager
        async def charge(self, **kwargs: Any) -> AsyncIterator[Any]:
            eventos.append("charge:entrada")
            async with fakes.budget.charge(**kwargs) as cobranca:
                yield cobranca
            eventos.append("charge:saida")

    class Verificador:
        name = "fake"

        async def verify(self, email: str) -> Any:
            eventos.append("verify")
            return await verificador.verify(email)

    original = contacts_repo.upsert_contact_check

    async def upsert(*args: Any, **kwargs: Any) -> bool:
        eventos.append("upsert_contact_check")
        return await original(*args, **kwargs)  # type: ignore[no-any-return]

    monkeypatch.setattr(paid_module, "upsert_contact_check", upsert)
    deps_embrulhado = dataclasses.replace(
        deps,
        suppression=Supressao(),  # type: ignore[arg-type]
        rate_limits=Limites(),  # type: ignore[arg-type]
        budget=Orcamento(),  # type: ignore[arg-type]
        email_verifier=Verificador(),  # type: ignore[arg-type]
    )

    cenario.roda(deps=deps_embrulhado)

    chave = value_hash(EMAIL_A, deps.settings.pepper)
    assert eventos == [
        f"exclusive:verify:EMAIL:{chave}",
        "is_suppressed",
        "charge:entrada",
        "provider:fake",
        "verify",
        "charge:saida",
        "upsert_contact_check",
    ]


@pytest.mark.parametrize(("unidades", "gasto"), [(1, Decimal("0.0039")), (0, Decimal(0))])
def test_cobranca_pelas_unidades_informadas(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    unidades: int,
    gasto: Decimal,
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=unidades)

    cenario.roda()

    assert len(fakes.budget.charges) == 1
    assert fakes.budget.charges[0].actual_units == unidades
    assert fakes.budget.spent_usd == gasto


def test_linha_gravada_e_contadores(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, clock: FrozenClock, deps: Deps
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)

    resultado = cenario.roda()

    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.DELIVERABLE
    assert linha.provider == "fake"
    assert linha.checked_at == clock.now()
    assert linha.expires_at == clock.now() + timedelta(days=deps.settings.email_check_ttl_days)
    assert linha.metadata_minimized == {"stage": "provider"}
    assert resultado.counters == {"email.status.deliverable": 1}
    assert resultado.outcome == StepOutcome.DONE
    assert resultado.next_step is None


def test_motivo_do_resultado_entra_na_linha(
    cenario: _Cenario, verificador: ScriptedEmailVerifier
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.UNDELIVERABLE, units=1, reason="rejected")

    cenario.roda()

    assert cenario.linha(EMAIL_A).metadata_minimized == {"stage": "provider", "reason": "rejected"}


def test_sem_saldo_grava_o_primeiro_e_propaga(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A, EMAIL_B)
    verificador.respond(None, EmailCheckStatus.DELIVERABLE, units=1)
    fakes.budget.set_limit(Decimal("0.0039"))

    with pytest.raises(BudgetExceededError):
        cenario.roda()

    assert len(verificador.calls) == 1
    assert len(fakes.budget.denied) == 1
    assert cenario.linha(EMAIL_A).status == EmailCheckStatus.DELIVERABLE
    segunda = cenario.linha(EMAIL_B)
    assert segunda.status == EmailCheckStatus.NOT_CHECKED
    assert segunda.metadata_minimized == {"stage": "free_passed"}


def test_deixou_de_ser_elegivel_dentro_do_exclusive_nao_chama(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, deps: Deps, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)

    class GravaNaEntrada(LockingRateLimits):
        @asynccontextmanager
        async def _entrada(self, key: str) -> AsyncIterator[None]:
            if key.startswith("verify:EMAIL:"):
                async with deps.session_factory() as session, session.begin():
                    await contacts_repo.upsert_contact_check(
                        session,
                        ContactCheckUpsert(
                            type=ContactType.EMAIL,
                            normalized_value=EMAIL_A,
                            status=EmailCheckStatus.DELIVERABLE,
                            provider="fake",
                            expires_at=deps.clock.now() + timedelta(days=90),
                            metadata_minimized={"stage": "provider"},
                        ),
                        pepper=deps.settings.pepper,
                        now=deps.clock.now(),
                    )
            async with LockingRateLimits.exclusive(self, key):
                yield

        def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
            return self._entrada(key)

    deps_gancho = dataclasses.replace(deps, rate_limits=GravaNaEntrada())

    resultado = cenario.roda(deps=deps_gancho)

    assert verificador.calls == []
    assert fakes.budget.charges == []
    assert resultado.outcome == StepOutcome.DONE
    assert resultado.counters == {}


def test_email_suprimido_nao_chama_nem_cobra(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)
    fakes.suppression.suppress(ContactType.EMAIL, EMAIL_A)

    resultado = cenario.roda()

    assert verificador.calls == []
    assert fakes.budget.charges == []
    assert resultado.counters == {"email.suppressed_skipped": 1}
    assert resultado.outcome == StepOutcome.DONE


def test_email_de_origem_registry_e_verificado_como_os_demais(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.contato(EMAIL_A, ContactOrigin.REGISTRY)
    cenario.verificacao(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)

    cenario.roda()

    assert verificador.calls == [EMAIL_A]
    assert len(fakes.budget.charges) == 1
    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.DELIVERABLE
    assert linha.provider == "fake"
    assert linha.metadata_minimized == {"stage": "provider"}


def test_erro_temporario_do_provedor_expirado_e_refeito(
    cenario: _Cenario, verificador: ScriptedEmailVerifier
) -> None:
    cenario.contato(EMAIL_A)
    cenario.verificacao(
        EMAIL_A,
        EmailCheckStatus.TEMPORARY_ERROR,
        stage="provider",
        provider="fake",
        expira_em_dias=0,
    )
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)

    cenario.roda()

    assert verificador.calls == [EMAIL_A]
    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.DELIVERABLE
    assert linha.metadata_minimized == {"stage": "provider"}
