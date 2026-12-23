"""Arnês da T3 (plano T3-02): mundo do cenário, fixtures e steps de empresa, limites e job.

Steps comuns a mais de um `.feature`. Fixtures `deps`, `handlers` e `evaluator` sobrescrevem
as da Fase 0 só neste diretório. Os `Dado` de sites/DNS/vínculos (T3-03) e os `Então` comuns
(T3-04) entram abaixo, no mesmo arquivo.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import pytest
from pytest_bdd import given, parsers, when
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import AppError
from app.core.normalize import normalize_cnpj
from app.core.usage import Charge, current_charge
from app.domain.deps import Deps
from app.domain.enums import CompanyDomainState, Eligibility, Step
from app.domain.models import (
    CandidateDossier,
    CompanyIdentity,
    JobOptions,
    MatchResult,
    SearchResult,
    StepContext,
)
from app.providers.fakes import FakeCompanyMatcher, FakeSearchProvider
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyRow
from app.services.domain_discovery.blocklist import BlockCategory, Blocklist
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.evaluator import CandidateEvaluator, EvaluationResult
from app.services.domain_discovery.free_handler import DomainFreeHandler
from app.services.domain_discovery.paid_handler import DomainPaidHandler
from app.wiring import build_handlers
from tests.acceptance.conftest import ScenarioState, create_scenario_job
from tests.conftest import Fakes

TEST_BLOCKLIST_ENTRIES = {
    "cnpj-agregador.example": BlockCategory.AGGREGATOR,
    "rede-social.example": BlockCategory.SOCIAL,
    "marketplace.example": BlockCategory.MARKETPLACE,
    "guia-local.example": BlockCategory.DIRECTORY,
}
TEST_FREE_EMAIL_DOMAINS = frozenset({"correio-gratis.example", "webmail-livre.example"})
TEST_HEURISTIC_TLDS = (".example", ".test")
SETTINGS_BY_STEP_TEXT = frozenset(
    {
        "DOMAIN_TTL_DAYS",
        "MAX_HEURISTIC_CANDIDATES",
        "SHARED_DOMAIN_ROOT_THRESHOLD",
        "SEARCH_RETRY_DAYS",
        "MAX_SEARCHES_PER_COMPANY",
    }
)


def build_test_blocklist() -> Blocklist:
    return Blocklist(TEST_BLOCKLIST_ENTRIES)


def is_test_free_email(domain: str) -> bool:
    return domain in TEST_FREE_EMAIL_DOMAINS


class TimedFetcher:
    """Embrulha o fetcher falso: cada leitura de home (caminho vazio ou `/`) gasta tempo."""

    def __init__(self, inner: Any, clock: FrozenClock, world: T3World) -> None:
        self._inner = inner
        self._clock = clock
        self._world = world

    async def fetch(self, url: str) -> Any:
        if urlsplit(url).path in ("", "/"):
            self._clock.advance(self._world.seconds_per_home)
        return await self._inner.fetch(url)


class NamedSearch:
    """Busca falsa com o nome `brave`, para a tarifa ser maior que zero (plano, DP2)."""

    name = "brave"

    def __init__(self, inner: FakeSearchProvider) -> None:
        self._inner = inner
        self.charge_at_call: list[Charge | None] = []

    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        self.charge_at_call.append(current_charge.get())
        return await self._inner.search(query, limit=limit)


class SwitchMatcher:
    """Matcher com o nome `openai`; `target` troca o falso pelo `LlmCompanyMatcher` real."""

    name = "openai"

    def __init__(self, inner: FakeCompanyMatcher) -> None:
        self.target: Any = inner
        self.calls: list[tuple[CompanyIdentity, tuple[CandidateDossier, ...]]] = []
        self.charge_at_call: list[Charge | None] = []

    async def match(
        self, company: CompanyIdentity, candidates: list[CandidateDossier]
    ) -> list[MatchResult]:
        self.charge_at_call.append(current_charge.get())
        self.calls.append((company, tuple(candidates)))
        result: list[MatchResult] = await self.target.match(company, candidates)
        return result


@dataclass
class T3World:
    """Estado de um cenário da T3 (plano, "Arnês de teste")."""

    search: NamedSearch
    matcher: SwitchMatcher
    companies: dict[str, uuid.UUID] = field(default_factory=dict)
    main_company_id: uuid.UUID | None = None
    candidate: Candidate | None = None
    candidate_company_id: uuid.UUID | None = None
    eval_result: EvaluationResult | None = None
    last_link: Any = None
    job_id: uuid.UUID | None = None
    options: JobOptions = field(default_factory=JobOptions)
    seconds_per_home: float = 0
    replay: Any = None
    results: list[Any] = field(default_factory=list)

    def main_id(self) -> uuid.UUID:
        assert self.main_company_id is not None, "nenhuma empresa foi criada no cenário"
        return self.main_company_id

    def company_id_of(self, cnpj: str | None) -> uuid.UUID:
        if cnpj is None:
            return self.main_id()
        return self.companies[normalize_cnpj(cnpj)]


@pytest.fixture
def t3(fakes: Fakes) -> T3World:
    return T3World(search=NamedSearch(fakes.search), matcher=SwitchMatcher(fakes.matcher))


@pytest.fixture
def deps(deps: Deps, fakes: Fakes, clock: FrozenClock, t3: T3World) -> Deps:
    return dataclasses.replace(
        deps,
        fetcher=TimedFetcher(fakes.fetcher, clock, t3),
        search=t3.search,
        matcher=t3.matcher,
    )


@pytest.fixture
def handlers(deps: Deps) -> dict[Step, Any]:
    result: dict[Step, Any] = dict(build_handlers(deps))
    result[Step.DOMAIN_FREE] = DomainFreeHandler(
        deps,
        blocklist=build_test_blocklist(),
        is_free_email=is_test_free_email,
        heuristic_tlds=TEST_HEURISTIC_TLDS,
    )
    result[Step.DOMAIN_PAID] = DomainPaidHandler(
        deps, blocklist=build_test_blocklist(), is_free_email=is_test_free_email
    )
    return result


@pytest.fixture
def evaluator(deps: Deps) -> CandidateEvaluator:
    return CandidateEvaluator(
        deps, blocklist=build_test_blocklist(), is_free_email=is_test_free_email
    )


# ---------------------------------------------------------------- Dado: empresas


def create_t3_company(
    t3: T3World,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    *,
    name: str,
    cnpj: str,
    trade_name: str | None = None,
    city: str | None = None,
    state: str | None = None,
    active: bool = True,
    session: AsyncSession,
    run: Callable[..., Any],
    now: Any,
) -> CompanyRow:
    normalized = normalize_cnpj(cnpj)
    fields: dict[str, Any] = {"trade_name": trade_name, "city": city, "state": state}
    row = make_company(name=name, cnpj=normalized, **fields)
    eligibility = Eligibility.ELIGIBLE if active else Eligibility.INELIGIBLE
    run(companies_repo.set_eligibility(session, row.id, eligibility, now=now))
    t3.companies[normalized] = row.id
    if t3.main_company_id is None:
        t3.main_company_id = row.id
    ctx.companies[name] = row.id
    ctx.cnpjs[name] = normalized
    return row


@given(
    parsers.re(
        r'^a empresa "(?P<name>[^"]*)" com CNPJ "(?P<cnpj>[^"]*)" ativa no cadastro, '
        r'em "(?P<city>[^"]*)"/"(?P<uf>[^"]*)"$'
    )
)
def _dado_empresa_ativa(
    name: str,
    cnpj: str,
    city: str,
    uf: str,
    t3: T3World,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    create_t3_company(
        t3, ctx, make_company, name=name, cnpj=cnpj, city=city, state=uf,
        session=db_session, run=run, now=clock.now(),
    )  # fmt: skip


@given(
    parsers.re(
        r'^a empresa "(?P<name>[^"]*)" com nome fantasia "(?P<trade>[^"]*)", '
        r'CNPJ "(?P<cnpj>[^"]*)", ativa no cadastro, em "(?P<city>[^"]*)"/"(?P<uf>[^"]*)"$'
    )
)
def _dado_empresa_com_fantasia(
    name: str,
    trade: str,
    cnpj: str,
    city: str,
    uf: str,
    t3: T3World,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    create_t3_company(
        t3, ctx, make_company, name=name, cnpj=cnpj, trade_name=trade, city=city, state=uf,
        session=db_session, run=run, now=clock.now(),
    )  # fmt: skip


@given(
    parsers.re(r'^a empresa "(?P<name>[^"]*)" com CNPJ "(?P<cnpj>[^"]*)" não ativa no cadastro$')
)
def _dado_empresa_inativa(
    name: str,
    cnpj: str,
    t3: T3World,
    ctx: ScenarioState,
    make_company: Callable[..., CompanyRow],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    create_t3_company(
        t3, ctx, make_company, name=name, cnpj=cnpj, active=False,
        session=db_session, run=run, now=clock.now(),
    )  # fmt: skip


@given(parsers.re(r'^os sufixos de heurística de teste "\.example" e "\.test"$'))
def _dado_sufixos(handlers: dict[Step, Any]) -> None:
    assert isinstance(handlers[Step.DOMAIN_FREE], DomainFreeHandler)


# ---------------------------------------------------------------- Dado: limites


@given(parsers.re(r"^(?P<name>[A-Z][A-Z_]+) vale (?P<value>\d+)$"))
def _dado_limite(name: str, value: str, deps: Deps) -> None:
    assert name in SETTINGS_BY_STEP_TEXT, f"limite desconhecido: {name}"
    setattr(deps.settings, name.lower(), int(value))


# ---------------------------------------------------------------- Dado: estado de domínio


def _set_state(
    t3: T3World,
    company_id: uuid.UUID,
    state: str,
    days_ago: int,
    session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    moment = clock.now() - timedelta(days=days_ago)
    run(
        companies_repo.set_domain_state(
            session, company_id, CompanyDomainState(state), now=moment, force=True
        )
    )


@given(
    parsers.re(r"^a empresa tem estado de domínio (?P<state>[A-Z_]+) decidido há (?P<n>\d+) dias$")
)
def _dado_estado_decidido_ha(
    state: str,
    n: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _set_state(t3, t3.main_id(), state, int(n), db_session, run, clock)


@given(parsers.re(r"^a empresa tem estado de domínio (?P<state>[A-Z_]+)$"))
def _dado_estado(
    state: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _set_state(t3, t3.main_id(), state, 0, db_session, run, clock)


@given(
    parsers.re(r'^a empresa de CNPJ "(?P<cnpj>[^"]*)" tem estado de domínio (?P<state>[A-Z_]+)$')
)
def _dado_estado_da_empresa(
    cnpj: str,
    state: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _set_state(t3, t3.company_id_of(cnpj), state, 0, db_session, run, clock)


@given(parsers.re(r"^a empresa tem estado de domínio NOT_FOUND e última busca há (?P<n>\d+) dias$"))
def _dado_nao_achada_ha(
    n: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _set_state(t3, t3.main_id(), "NOT_FOUND", int(n), db_session, run, clock)
    moment = clock.now() - timedelta(days=int(n))
    run(companies_repo.mark_searched(db_session, t3.main_id(), now=moment))


# ---------------------------------------------------------------- Dado: job


@given(
    parsers.re(
        r"^um job com busca (?P<search>habilitada|desabilitada), "
        r'LLM (?P<llm>habilitado|desabilitado) e orçamento de "(?P<value>[^"]*)" dólar$'
    )
)
def _dado_job(
    search: str,
    llm: str,
    value: str,
    t3: T3World,
    ctx: ScenarioState,
    fakes: Fakes,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    t3.options = JobOptions(search_enabled=search == "habilitada", llm_enabled=llm == "habilitado")
    create_scenario_job(ctx, db_session, run, clock.now(), options=t3.options, budget=value)
    t3.job_id = ctx.job_id
    fakes.budget.set_limit(Decimal(value))


@given(parsers.re(r"^o orçamento do job está esgotado$"))
def _dado_orcamento_esgotado(fakes: Fakes) -> None:
    fakes.budget.set_limit(Decimal("0"))


# ---------------------------------------------------------------- Quando


def _run_step(
    step: Step,
    company_id: uuid.UUID,
    attempt: int,
    t3: T3World,
    ctx: ScenarioState,
    handlers: dict[Step, Any],
    run: Callable[..., Any],
) -> None:
    context = StepContext(
        job_id=t3.job_id or ctx.job_id or uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=company_id,
        step=step,
        options=t3.options,
        attempt=attempt,
    )
    t3.eval_result = None
    ctx.result = None
    ctx.error = None
    try:
        ctx.result = run(handlers[step].handle(context))
    except AppError as error:
        ctx.error = error
    t3.results.append((ctx.result, ctx.error))


@when(
    parsers.re(
        r"^a etapa (?P<step>DOMAIN_FREE|DOMAIN_PAID) roda (?P<twice>duas vezes )?"
        r'para a empresa(?: de CNPJ "(?P<cnpj>[^"]*)")?(?: na tentativa (?P<attempt>\d+))?$'
    )
)
def _quando_etapa_roda(
    step: str,
    twice: str | None,
    cnpj: str | None,
    attempt: str | None,
    t3: T3World,
    ctx: ScenarioState,
    handlers: dict[Step, Any],
    run: Callable[..., Any],
) -> None:
    company_id = t3.company_id_of(cnpj)
    for _ in range(2 if twice else 1):
        _run_step(Step[step], company_id, int(attempt or 1), t3, ctx, handlers, run)


@when(parsers.re(r"^o candidato é avaliado na etapa (?P<step>DOMAIN_FREE|DOMAIN_PAID)$"))
def _quando_candidato_avaliado(
    step: str,
    t3: T3World,
    ctx: ScenarioState,
    evaluator: CandidateEvaluator,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    assert t3.candidate is not None, "nenhum candidato foi definido no cenário"
    company_id = t3.candidate_company_id or t3.main_id()
    company = run(companies_repo.get_company(db_session, company_id))
    assert company is not None
    ctx.error = None
    t3.eval_result = None
    try:
        t3.eval_result = run(evaluator.evaluate(company, t3.candidate))
    except AppError as error:
        ctx.error = error


@when(parsers.re(r"^o estado de domínio da empresa volta a PENDING$"))
def _quando_volta_a_pending(
    t3: T3World, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    run(
        companies_repo.set_domain_state(
            db_session,
            t3.main_id(),
            CompanyDomainState.PENDING,
            now=clock.now(),
            force=True,
        )
    )
