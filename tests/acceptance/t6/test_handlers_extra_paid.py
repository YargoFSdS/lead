"""Testes com banco do handler pago da T6 (spec 06, §5.4 e §6 R11 a R16; plano T6-19).

Funções síncronas: `run` executa os aguardáveis no laço único dos testes. Verificador e orçamento
são dublês (`ScriptedEmailVerifier`, `FakeBudgetGate` com tarifa de teste); nenhuma chamada de rede.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import (
    BudgetExceededError,
    PermanentError,
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
    RetryableError,
)
from app.core.hashing import value_hash
from app.core.logging import mask_text
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    MxStatus,
    Step,
    StepOutcome,
    SuppressionReason,
)
from app.domain.models import JobOptions, StepContext, StepResult
from app.providers.fakes import FakeRateLimits
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyRow, ContactCheckRow, DomainRow, SuppressionRow
from app.repositories.suppression import add_suppression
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
DOMINIO_CATCH = "pegatudo.example"
CATCH_A = "a@pegatudo.example"
CATCH_B = "b@pegatudo.example"
CATCH_C = "c@pegatudo.example"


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
        self.contato_de(self.company_id, valor, origem)

    def contato_de(
        self, company_id: uuid.UUID, valor: str, origem: ContactOrigin = ContactOrigin.IMPORT
    ) -> None:
        gravar_contato(
            self.deps,
            self.session,
            self.run,
            ContactUpsert(
                type=ContactType.EMAIL,
                normalized_value=valor,
                origin=origem,
                company_id=company_id,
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

    def dominio(
        self,
        fqdn: str,
        *,
        catch_all: bool | None,
        verificado_em: datetime | None,
        mx: MxStatus = MxStatus.HAS_MX,
    ) -> None:
        """Domínio com MX e marca de catch-all; `verificado_em=None` deixa `checked_at` nulo."""
        dominio = self.run(domains_repo.get_or_create_domain(self.session, fqdn))
        if verificado_em is None:
            self.run(
                self.session.execute(
                    update(DomainRow)
                    .where(DomainRow.id == dominio.id)
                    .values(mx_status=mx, checked_at=None)
                )
            )
        else:
            self.run(
                domains_repo.set_dns_result(
                    self.session, dominio.id, mx_status=mx, now=verificado_em
                )
            )
        self.run(domains_repo.set_catch_all(self.session, dominio.id, catch_all))

    def dominio_lido(self, fqdn: str) -> DomainRow:
        dominio: DomainRow | None = self.run(domains_repo.get_domain_by_fqdn(self.session, fqdn))
        assert dominio is not None
        return dominio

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
        "is_suppressed",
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


# --- T6-20: catch-all por domínio (R14, D6-2) e R16 ---------------------------------------------


def test_catch_all_do_provedor_marca_o_dominio_e_nunca_vira_entregavel(
    cenario: _Cenario, verificador: ScriptedEmailVerifier
) -> None:
    cenario.pronto(CATCH_A)
    verificador.respond(CATCH_A, EmailCheckStatus.CATCH_ALL, units=0)

    resultado = cenario.roda()

    assert cenario.dominio_lido(DOMINIO_CATCH).catch_all is True
    linha = cenario.linha(CATCH_A)
    assert linha.status == EmailCheckStatus.CATCH_ALL
    assert linha.provider == "fake"
    assert linha.metadata_minimized == {"stage": "provider"}
    assert resultado.counters == {"email.status.catch_all": 1}


def test_marca_valida_com_89_dias_e_atalho_sem_chamada_nem_cobranca(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes, deps: Deps
) -> None:
    assert deps.settings.domain_ttl_days == 90
    agora = deps.clock.now()
    cenario.dominio(DOMINIO_CATCH, catch_all=True, verificado_em=agora - timedelta(days=89))
    cenario.pronto(CATCH_A)

    resultado = cenario.roda()

    assert verificador.calls == []
    assert fakes.budget.charges == []
    linha = cenario.linha(CATCH_A)
    assert linha.status == EmailCheckStatus.CATCH_ALL
    assert linha.provider == "fake"
    assert linha.metadata_minimized == {"stage": "domain_cache"}
    assert resultado.counters == {"email.status.catch_all": 1, "email.catch_all_cached": 1}


def test_marca_vencida_ha_91_dias_nao_e_atalho(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes, deps: Deps
) -> None:
    assert deps.settings.domain_ttl_days == 90
    agora = deps.clock.now()
    cenario.dominio(DOMINIO_CATCH, catch_all=True, verificado_em=agora - timedelta(days=91))
    cenario.pronto(CATCH_A)
    verificador.respond(CATCH_A, EmailCheckStatus.DELIVERABLE, units=1)

    resultado = cenario.roda()

    assert verificador.calls == [CATCH_A]
    assert len(fakes.budget.charges) == 1
    assert "email.catch_all_cached" not in resultado.counters
    assert resultado.counters == {"email.status.deliverable": 1}


def test_marca_sem_data_de_verificacao_nao_e_atalho(
    cenario: _Cenario, verificador: ScriptedEmailVerifier
) -> None:
    cenario.dominio(DOMINIO_CATCH, catch_all=True, verificado_em=None)
    cenario.pronto(CATCH_A)
    verificador.respond(CATCH_A, EmailCheckStatus.DELIVERABLE, units=1)

    cenario.roda()

    assert verificador.calls == [CATCH_A]


def test_mx_temporario_nao_e_atalho_mesmo_com_marca(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, clock: FrozenClock
) -> None:
    cenario.dominio(
        DOMINIO_CATCH,
        catch_all=True,
        verificado_em=clock.now(),
        mx=MxStatus.TEMPORARY_ERROR,
    )
    cenario.pronto(CATCH_A)
    verificador.respond(CATCH_A, EmailCheckStatus.DELIVERABLE, units=1)

    cenario.roda()

    assert verificador.calls == [CATCH_A]


def test_primeiro_catch_all_do_lote_poupa_os_demais_enderecos(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(CATCH_A, CATCH_B, CATCH_C)
    verificador.respond(None, EmailCheckStatus.CATCH_ALL, units=0, domain=DOMINIO_CATCH)

    resultado = cenario.roda()

    assert verificador.calls == [CATCH_A]
    assert len(fakes.budget.charges) == 1
    for valor in (CATCH_A, CATCH_B, CATCH_C):
        assert cenario.linha(valor).status == EmailCheckStatus.CATCH_ALL
    assert cenario.linha(CATCH_B).metadata_minimized == {"stage": "domain_cache"}
    assert cenario.linha(CATCH_C).metadata_minimized == {"stage": "domain_cache"}
    assert resultado.counters == {"email.status.catch_all": 3, "email.catch_all_cached": 2}


def test_marca_vencida_nao_e_alterada_pela_fase_paga(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, deps: Deps
) -> None:
    agora = deps.clock.now()
    cenario.dominio(DOMINIO_CATCH, catch_all=True, verificado_em=agora - timedelta(days=91))
    checado_antes = cenario.dominio_lido(DOMINIO_CATCH).checked_at
    cenario.pronto(CATCH_A)
    verificador.respond(CATCH_A, EmailCheckStatus.DELIVERABLE, units=1)

    cenario.roda()

    dominio = cenario.dominio_lido(DOMINIO_CATCH)
    assert dominio.catch_all is True
    assert dominio.checked_at == checado_antes


def test_valor_suprimido_de_dominio_catch_all_nao_usa_atalho_nem_chamada(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes, deps: Deps
) -> None:
    cenario.dominio(DOMINIO_CATCH, catch_all=True, verificado_em=deps.clock.now())
    cenario.pronto(CATCH_A)
    fakes.suppression.suppress(ContactType.EMAIL, CATCH_A)

    resultado = cenario.roda()

    assert verificador.calls == []
    assert fakes.budget.charges == []
    assert resultado.counters == {"email.suppressed_skipped": 1}


# --- T6-21: falhas do provedor e gravação recusada (R16 D6-1, R17) ----------------------------


def _suprime_so_no_banco(cenario: _Cenario, valor: str) -> None:
    cenario.session.add(
        SuppressionRow(
            type=ContactType.EMAIL,
            value_hash=value_hash(valor, cenario.deps.settings.pepper),
            reason=SuppressionReason.OPPOSITION,
            created_at=cenario.deps.clock.now(),
        )
    )
    cenario.run(cenario.session.flush())


def _linhas_de_verificacao(cenario: _Cenario, valor: str) -> int:
    digest = value_hash(valor, cenario.deps.settings.pepper)
    rows = cenario.run(
        cenario.session.execute(select(ContactCheckRow).where(ContactCheckRow.value_hash == digest))
    )
    return len(rows.scalars().all())


def test_limite_de_requisicoes_libera_reserva_grava_erro_e_adia(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes, clock: FrozenClock
) -> None:
    cenario.pronto(EMAIL_A, EMAIL_B)
    erro = ProviderRateLimitedError(
        "limite", error_code="EMAIL_VERIFIER_RATE_LIMIT", retry_after_seconds=30
    )
    verificador.fail(None, erro)

    with pytest.raises(ProviderRateLimitedError) as exc:
        cenario.roda()

    assert exc.value is erro
    assert verificador.calls == [EMAIL_A]
    assert len(fakes.budget.charges) == 1
    assert fakes.budget.charges[0].actual_units == 0
    assert fakes.budget.spent_usd == Decimal(0)
    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.TEMPORARY_ERROR
    assert linha.provider == "fake"
    assert linha.metadata_minimized == {"stage": "provider", "reason": "EMAIL_VERIFIER_RATE_LIMIT"}
    assert linha.expires_at == clock.now()
    assert fakes.rate_limits.deferred == [("fake", 30)]
    assert cenario.linha(EMAIL_B).status == EmailCheckStatus.NOT_CHECKED


def test_adia_o_provedor_mesmo_se_a_gravacao_do_erro_falhar(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.fail(
        None,
        ProviderRateLimitedError(
            "limite", error_code="EMAIL_VERIFIER_RATE_LIMIT", retry_after_seconds=30
        ),
    )

    async def _falha(*_: Any, **__: Any) -> None:
        raise RuntimeError("gravacao indisponivel")

    monkeypatch.setattr(paid_module, "_grava_erro_temporario", _falha)

    with pytest.raises(RuntimeError):
        cenario.roda()

    assert fakes.rate_limits.deferred == [("fake", 30)]


def test_log_final_t6_paid_done_no_done_e_no_skipped(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, log_lines: list[str]
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(None, EmailCheckStatus.DELIVERABLE, units=1)

    resultado = cenario.roda()
    assert resultado.outcome == StepOutcome.DONE
    cenario.roda()  # nada elegivel: SKIPPED

    finais = [r for r in (json.loads(x) for x in log_lines) if r.get("event") == "t6.paid.done"]
    assert len(finais) == 2
    # o log passa por mask_text (R8): um UUID aleatório cuja cauda tem 11 dígitos seguidos sai
    # mascarado (limitação de app/core/logging.py, congelado); o esperado aplica a mesma máscara.
    assert finais[0]["job_id"] == mask_text(str(cenario.job_id))
    assert finais[0]["company_id"] == mask_text(str(cenario.company_id))
    assert finais[0]["counters"] == {"email.status.deliverable": 1}
    assert finais[1]["counters"] == {}
    assert EMAIL_A not in "\n".join(log_lines)


def test_timeout_repropaga_a_classe_e_nao_adia_sem_retry_after(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.fail(None, ProviderTimeoutError("t", error_code="EMAIL_VERIFIER_TIMEOUT"))

    with pytest.raises(ProviderTimeoutError):
        cenario.roda()

    assert fakes.rate_limits.deferred == []
    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.TEMPORARY_ERROR
    assert linha.metadata_minimized["reason"] == "EMAIL_VERIFIER_TIMEOUT"


@pytest.mark.parametrize(
    "erro",
    [
        ProviderPermanentError("p", error_code="EMAIL_VERIFIER_REJECTED"),
        ProviderAuthError("a", error_code="EMAIL_VERIFIER_AUTH"),
    ],
)
def test_falha_definitiva_libera_reserva_e_nao_grava(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes, erro: Exception
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.fail(None, erro)

    with pytest.raises(type(erro)) as exc:
        cenario.roda()

    assert exc.value is erro
    assert fakes.budget.charges[0].actual_units == 0
    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.NOT_CHECKED
    assert linha.metadata_minimized == {"stage": "free_passed"}


def test_resultado_temporary_error_grava_e_levanta_retentavel(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes, clock: FrozenClock
) -> None:
    cenario.pronto(EMAIL_A, EMAIL_B)
    verificador.respond(None, EmailCheckStatus.TEMPORARY_ERROR, units=1, reason="provider_error")

    with pytest.raises(RetryableError) as exc:
        cenario.roda()

    assert exc.value.code == "EMAIL_VERIFIER_TEMPORARY"
    assert verificador.calls == [EMAIL_A]
    assert fakes.budget.charges[0].actual_units == 1
    linha = cenario.linha(EMAIL_A)
    assert linha.status == EmailCheckStatus.TEMPORARY_ERROR
    assert linha.provider == "fake"
    assert linha.metadata_minimized == {"stage": "provider", "reason": "provider_error"}
    assert linha.expires_at == clock.now()
    assert cenario.linha(EMAIL_B).status == EmailCheckStatus.NOT_CHECKED


def test_resultado_not_checked_e_defeito_do_adaptador(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.NOT_CHECKED, units=1)

    with pytest.raises(PermanentError) as exc:
        cenario.roda()

    assert exc.value.code == "EMAIL_VERIFIER_BAD_RESULT"
    assert cenario.linha(EMAIL_A).status == EmailCheckStatus.NOT_CHECKED
    assert cenario.linha(EMAIL_A).metadata_minimized == {"stage": "free_passed"}
    assert fakes.budget.charges[0].settled


def test_cancelamento_repropaga_e_nao_deixa_reserva_nem_linha(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)

    async def _cancela(_: str) -> None:
        raise asyncio.CancelledError

    verificador.on_verify = _cancela

    with pytest.raises(asyncio.CancelledError):
        cenario.roda()

    assert len(fakes.budget.charges) == 1
    assert fakes.budget.charges[0].settled
    assert cenario.linha(EMAIL_A).status == EmailCheckStatus.NOT_CHECKED


def test_sem_saldo_nao_grava_temporary_error(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(EMAIL_A)
    fakes.budget.set_limit(Decimal(0))

    with pytest.raises(BudgetExceededError):
        cenario.roda()

    assert verificador.calls == []
    assert cenario.linha(EMAIL_A).status == EmailCheckStatus.NOT_CHECKED
    assert cenario.linha(EMAIL_A).metadata_minimized == {"stage": "free_passed"}


def _suprime_com_add_suppression(cenario: _Cenario, valor: str, fakes: Fakes) -> Any:
    async def _gancho(email: str) -> None:
        if email != valor:
            return
        async with cenario.deps.session_factory() as session, session.begin():
            await add_suppression(
                session,
                contact_type=ContactType.EMAIL,
                normalized_value=valor,
                reason=SuppressionReason.OPPOSITION,
                pepper=cenario.deps.settings.pepper,
                now=cenario.deps.clock.now(),
            )
        fakes.suppression.suppress(ContactType.EMAIL, valor)

    return _gancho


def _eventos(log_lines: list[str], evento: str) -> list[dict[str, Any]]:
    achados = [json.loads(linha) for linha in log_lines]
    return [d for d in achados if evento in json.dumps(d)]


def test_suprimido_durante_a_chamada_nao_grava_e_segue(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    cenario.pronto(EMAIL_A, EMAIL_B)
    verificador.respond(None, EmailCheckStatus.DELIVERABLE, units=1)
    verificador.on_verify = _suprime_com_add_suppression(cenario, EMAIL_A, fakes)

    resultado = cenario.roda()

    assert resultado.outcome == StepOutcome.DONE
    assert _linhas_de_verificacao(cenario, EMAIL_A) == 0
    assert resultado.counters == {
        "email.suppressed_skipped": 1,
        "email.status.deliverable": 1,
    }
    assert cenario.linha(EMAIL_B).status == EmailCheckStatus.DELIVERABLE
    assert verificador.calls == [EMAIL_A, EMAIL_B]
    assert [c.actual_units for c in fakes.budget.charges] == [1, 1]
    eventos = _eventos(log_lines, "t6.paid.write_skipped")
    assert len(eventos) == 1
    assert eventos[0]["level"] in {"WARNING", "warning"}
    assert value_hash(EMAIL_A, cenario.deps.settings.pepper)[:8] in json.dumps(eventos[0])
    assert EMAIL_A not in "\n".join(log_lines)


def test_suprimido_durante_a_chamada_com_catch_all_marca_o_dominio(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, fakes: Fakes
) -> None:
    cenario.pronto(CATCH_A)
    verificador.respond(None, EmailCheckStatus.CATCH_ALL, units=1)
    verificador.on_verify = _suprime_com_add_suppression(cenario, CATCH_A, fakes)

    resultado = cenario.roda()

    assert _linhas_de_verificacao(cenario, CATCH_A) == 0
    assert cenario.dominio_lido(DOMINIO_CATCH).catch_all is True
    assert resultado.counters == {"email.suppressed_skipped": 1}


def test_suprimido_durante_chamada_que_falha_repropaga_o_erro(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.fail(None, ProviderTimeoutError("t", error_code="EMAIL_VERIFIER_TIMEOUT"))
    verificador.on_verify = _suprime_com_add_suppression(cenario, EMAIL_A, fakes)

    with pytest.raises(ProviderTimeoutError):
        cenario.roda()

    assert _linhas_de_verificacao(cenario, EMAIL_A) == 0
    assert len(_eventos(log_lines, "t6.paid.write_skipped")) == 1
    assert EMAIL_A not in "\n".join(log_lines)


def test_atalho_de_catch_all_recusado_nao_conta(
    cenario: _Cenario, verificador: ScriptedEmailVerifier, deps: Deps, log_lines: list[str]
) -> None:
    cenario.dominio(DOMINIO_CATCH, catch_all=True, verificado_em=deps.clock.now())
    cenario.pronto(CATCH_A)
    _suprime_so_no_banco(cenario, CATCH_A)

    resultado = cenario.roda()

    assert verificador.calls == []
    assert "email.status.catch_all" not in resultado.counters
    assert "email.catch_all_cached" not in resultado.counters
    assert len(_eventos(log_lines, "t6.paid.write_skipped")) == 1


# --- Concorrência (R11, T6-22) -------------------------------------------------------------------


def _duas_empresas_ao_mesmo_tempo(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    make_company: MakeCompany,
    committed_session_factory: Any,
    db_connection: Any,
    rate_limits: Any,
) -> list[StepResult]:
    """Mesmo e-mail aprovado em duas empresas; dois `handle` em `asyncio.gather`."""
    cenario.pronto(EMAIL_A)
    outra = make_company().id
    cenario.contato_de(outra, EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)
    cenario.run(cenario.session.commit())
    cenario.run(db_connection.commit())
    deps2 = dataclasses.replace(
        cenario.deps, session_factory=committed_session_factory, rate_limits=rate_limits
    )
    handler = ValidatePaidHandler(deps2)
    contextos = [
        StepContext(
            job_id=cenario.job_id,
            job_item_id=uuid.uuid4(),
            company_id=cid,
            step=Step.VALIDATE_PAID,
            options=JobOptions(email_verification_enabled=True),
            attempt=1,
        )
        for cid in (cenario.company_id, outra)
    ]

    async def _gather() -> list[StepResult]:
        return list(await asyncio.gather(*(handler.handle(c) for c in contextos)))

    resultados = cenario.run(_gather())
    cenario.session.expire_all()
    return resultados


def test_mesmo_valor_em_duas_empresas_ao_mesmo_tempo_e_pago_uma_vez(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    make_company: MakeCompany,
    committed_session_factory: Any,
    db_connection: Any,
) -> None:
    """R11: com exclusão por valor, uma chamada, uma linha DELIVERABLE e uma cobrança."""
    _duas_empresas_ao_mesmo_tempo(
        cenario,
        verificador,
        make_company,
        committed_session_factory,
        db_connection,
        LockingRateLimits(),
    )

    assert len(verificador.calls) == 1
    assert cenario.linha(EMAIL_A).status == EmailCheckStatus.DELIVERABLE
    assert len(fakes.budget.charges) == 1


def test_sem_exclusao_o_mesmo_valor_e_pago_duas_vezes(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    make_company: MakeCompany,
    committed_session_factory: Any,
    db_connection: Any,
) -> None:
    """Contraprova: sem exclusão (`FakeRateLimits`) há duas chamadas; o teste mede a exclusão."""
    _duas_empresas_ao_mesmo_tempo(
        cenario,
        verificador,
        make_company,
        committed_session_factory,
        db_connection,
        FakeRateLimits(),
    )

    assert len(verificador.calls) == 2
    assert len(fakes.budget.charges) == 2


class _SupressaoSequencial:
    """Responde `False` na primeira consulta e `True` nas seguintes (M4)."""

    def __init__(self, falha_na_segunda: bool = False) -> None:
        self.consultas = 0
        self._falha = falha_na_segunda

    async def is_suppressed(self, tipo: ContactType, valor: str) -> bool:
        self.consultas += 1
        if self.consultas == 1:
            return False
        if self._falha:
            raise RuntimeError("verificador de supressão indisponível")
        return True


def test_m4_suprimido_na_reconferencia_nao_chama_nem_gasta(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    deps: Deps,
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)
    supressao = _SupressaoSequencial()
    deps2 = dataclasses.replace(deps, suppression=supressao)  # type: ignore[arg-type]

    resultado = cenario.roda(deps=deps2)

    assert supressao.consultas == 2
    assert verificador.calls == []
    assert fakes.budget.spent_usd == Decimal(0)
    assert all(c.actual_cost_usd == Decimal(0) for c in fakes.budget.charges)
    assert resultado.outcome == StepOutcome.DONE
    assert resultado.counters == {"email.suppressed_skipped": 1}


def test_m4_falha_do_verificador_na_reconferencia_e_falha_fechada(
    cenario: _Cenario,
    verificador: ScriptedEmailVerifier,
    fakes: Fakes,
    deps: Deps,
) -> None:
    cenario.pronto(EMAIL_A)
    verificador.respond(EMAIL_A, EmailCheckStatus.DELIVERABLE, units=1)
    deps2 = dataclasses.replace(
        deps,
        suppression=_SupressaoSequencial(falha_na_segunda=True),  # type: ignore[arg-type]
    )

    with pytest.raises(RuntimeError):
        cenario.roda(deps=deps2)

    assert verificador.calls == []
    assert fakes.budget.spent_usd == Decimal(0)
