"""Arnês da T3 (plano T3-02): mundo do cenário, fixtures e steps de empresa, limites e job.

Steps comuns a mais de um `.feature`. Fixtures `deps`, `handlers` e `evaluator` sobrescrevem
as da Fase 0 só neste diretório. Os `Dado` de sites/DNS/vínculos (T3-03) e os `Então` comuns
(T3-04) entram abaixo, no mesmo arquivo.
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from pytest_bdd import given, parsers, then, when
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import (
    AppError,
    BudgetExceededError,
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
)
from app.core.normalize import (
    cnpj_is_head,
    normalize_cnpj,
    normalize_email,
    normalize_fqdn,
)
from app.core.usage import Charge, current_charge
from app.domain.counters import COUNTER_KEYS
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    DecidedBy,
    DnsStatus,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    EmailDomainKind,
    FetchStatus,
    JobItemStatus,
    RegistryStatus,
    SharedReason,
    Step,
    StepOutcome,
)
from app.domain.models import (
    CandidateDossier,
    CompanyIdentity,
    JobOptions,
    MatchResult,
    SearchResult,
    StepContext,
)
from app.providers.fakes import FakeCompanyMatcher, FakeSearchProvider
from app.providers.search.brave import parse_brave_response
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import registry as registry_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, JobItemRow
from app.repositories.types import ContactUpsert, LinkDecision, LinkProposal, RegistryRecordUpsert
from app.services.company_matching.llm_matcher import LlmCompanyMatcher
from app.services.domain_discovery.blocklist import BlockCategory, Blocklist
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.constants import RULE_VERSION, RULE_VERSION_SINCE
from app.services.domain_discovery.evaluator import CandidateEvaluator, EvaluationResult
from app.services.domain_discovery.free_handler import DomainFreeHandler
from app.services.domain_discovery.heuristic import generate_candidates
from app.services.domain_discovery.paid_handler import DomainPaidHandler
from app.wiring import build_handlers
from tests.acceptance.conftest import (
    REGISTRY_SNAPSHOT,
    TEST_PEPPER,
    ScenarioState,
    create_scenario_job,
)
from tests.conftest import Fakes
from tests.fixtures.t3.banco import links_of, pick_link
from tests.fixtures.t3.replay_llm import ReplayLlmClient
from tests.fixtures.t3.sites import register_site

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
def t3(fakes: Fakes, log_lines: list[str]) -> T3World:
    # log_lines cedo: o handler do When precisa gravar antes do Then ler.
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


# ------------------------------------------------------- Dado: sites, DNS, busca, LLM (T3-03)

FIXTURES_T3 = Path(__file__).resolve().parents[2] / "fixtures" / "t3"
HEURISTIC_LIMIT = 12
_EMAIL_SOURCES = frozenset({DomainSource.IMPORT_EMAIL, DomainSource.REGISTRY_EMAIL})


def _kind_for(source: DomainSource) -> DomainLinkKind:
    return DomainLinkKind.EMAIL if source in _EMAIL_SOURCES else DomainLinkKind.WEBSITE


def _fqdn_de(raw: str) -> str:
    fqdn = normalize_fqdn(raw)
    assert fqdn is not None, f"domínio inválido no cenário: {raw}"
    return fqdn


def _main_row(t3: T3World, session: AsyncSession, run: Callable[..., Any]) -> CompanyRow:
    row = run(companies_repo.get_company(session, t3.main_id()))
    assert row is not None, "empresa principal sumiu do banco"
    result: CompanyRow = row
    return result


def _domain_id(session: AsyncSession, run: Callable[..., Any], fqdn: str) -> uuid.UUID:
    domain = run(domains_repo.get_or_create_domain(session, fqdn))
    result: uuid.UUID = domain.id
    return result


def _candidatos_de_heuristica(
    t3: T3World, session: AsyncSession, run: Callable[..., Any]
) -> list[str]:
    company = _main_row(t3, session, run)
    return generate_candidates(
        company.trade_name,
        company.legal_name or "",
        tlds=TEST_HEURISTIC_TLDS,
        limit=HEURISTIC_LIMIT,
    )


def _propose(
    t3: T3World,
    session: AsyncSession,
    run: Callable[..., Any],
    now: Any,
    fqdn: str,
    source: DomainSource,
) -> None:
    proposal = LinkProposal(
        company_id=t3.main_id(),
        domain_id=_domain_id(session, run, fqdn),
        kind=_kind_for(source),
        source=source,
    )
    run(links_repo.propose_link(session, proposal, now=now))


def _decide(
    session: AsyncSession,
    run: Callable[..., Any],
    now: Any,
    company_id: uuid.UUID,
    fqdn: str,
    *,
    source: DomainSource,
    status: DomainLinkStatus,
    decided_by: DecidedBy,
    reasons: tuple[str, ...] = (),
    rule_version: str | None = None,
) -> None:
    decision = LinkDecision(
        company_id=company_id,
        domain_id=_domain_id(session, run, fqdn),
        kind=_kind_for(source),
        source=source,
        status=status,
        decided_by=decided_by,
        reasons=reasons,
        rule_version=rule_version,
    )
    applied = run(links_repo.decide_link(session, decision, now=now))
    assert applied, f"decisão do vínculo com {fqdn} não foi aplicada"


def _recompute(
    session: AsyncSession, run: Callable[..., Any], now: Any, company_id: uuid.UUID
) -> None:
    run(links_repo.recompute_company_domain_state(session, company_id, now=now))


def _erro_de_busca(falha: str) -> AppError:
    if falha == "limite de taxa (429 RATE_LIMITED)":
        return ProviderRateLimitedError("", error_code="SEARCH_RATE_LIMITED")
    if falha == "tempo esgotado":
        return ProviderTimeoutError("", error_code="SEARCH_UNAVAILABLE")
    if falha == "cota esgotada (429 QUOTA_LIMITED)":
        return ProviderPermanentError("", error_code="SEARCH_QUOTA_EXHAUSTED")
    if falha == "chave inválida (422)":
        return ProviderAuthError("", error_code="SEARCH_AUTH")
    raise AssertionError(f"falha de busca sem mapeamento na R39: {falha}")


@given(
    parsers.re(
        r'^o site "(?P<host>[^"]*)" serve a fixture "(?P<fixture>[^"]*)"(?P<em_http> em http)?$'
    )
)
def _dado_site_serve_fixture(host: str, fixture: str, em_http: str | None, fakes: Fakes) -> None:
    register_site(fakes.fetcher, host, fixture, scheme="http" if em_http else "https")


@given(parsers.re(r'^o site "(?P<host>[^"]*)" redireciona para "(?P<destino>[^"]*)"$'))
def _dado_site_redireciona(host: str, destino: str, fakes: Fakes) -> None:
    fakes.fetcher.add_html(f"https://{host}/", "<html></html>", final_url=destino)


@given(parsers.re(r'^o site "(?P<host>[^"]*)" responde com erro de rede em https e em http$'))
def _dado_site_erro_ambos(host: str, fakes: Fakes) -> None:
    for scheme in ("https", "http"):
        fakes.fetcher.add_status(f"{scheme}://{host}/", FetchStatus.NETWORK_ERROR)


@given(parsers.re(r'^o site "(?P<host>[^"]*)" responde com erro de rede só em https$'))
def _dado_site_erro_so_https(host: str, fakes: Fakes) -> None:
    fakes.fetcher.add_status(f"https://{host}/", FetchStatus.NETWORK_ERROR)


@given(parsers.re(r'^o site "(?P<host>[^"]*)" responde com tempo esgotado em https e em http$'))
def _dado_site_tempo_esgotado_ambos(host: str, fakes: Fakes) -> None:
    for scheme in ("https", "http"):
        fakes.fetcher.add_status(f"{scheme}://{host}/", FetchStatus.TIMEOUT)


@given(parsers.re(r"^cada candidato avaliado consome (?P<n>\d+) segundos do relógio falso$"))
def _dado_segundos_por_home(n: str, t3: T3World) -> None:
    t3.seconds_per_home = float(n)


@given(parsers.re(r'^o domínio "(?P<fqdn>[^"]*)" resolve no DNS$'))
def _dado_dominio_resolve(fqdn: str, fakes: Fakes) -> None:
    fakes.dns.add_host(fqdn)


@given(parsers.re(r"^nenhum candidato de heurística resolve no DNS$"))
def _dado_nenhum_candidato_resolve() -> None:
    """Nada a fazer: o `FakeDnsResolver` responde NXDOMAIN para o que não está configurado."""


@given(parsers.re(r"^o DNS responde erro temporário para todos os candidatos de heurística$"))
def _dado_dns_erro_temporario(
    t3: T3World, db_session: AsyncSession, run: Callable[..., Any], fakes: Fakes
) -> None:
    for fqdn in _candidatos_de_heuristica(t3, db_session, run):
        for host in (fqdn, f"www.{fqdn}"):
            fakes.dns.set_host_status(host, DnsStatus.TEMPORARY_ERROR)


@given(
    parsers.re(
        r"^todos os candidatos de heurística resolvem no DNS "
        r'e servem a fixture "(?P<fixture>[^"]*)"$'
    )
)
def _dado_candidatos_resolvem_e_servem(
    fixture: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any], fakes: Fakes
) -> None:
    for fqdn in _candidatos_de_heuristica(t3, db_session, run):
        fakes.dns.add_host(fqdn)
        fakes.dns.add_host(f"www.{fqdn}")
        register_site(fakes.fetcher, fqdn, fixture)


@given(parsers.re(r'^a empresa foi importada com o site "(?P<url>[^"]*)"$'))
def _dado_importada_com_site(
    url: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    _propose(t3, db_session, run, clock.now(), _fqdn_de(url), DomainSource.INFORMED)


@given(parsers.re(r'^a empresa foi importada com o e-mail "(?P<email>[^"]*)"$'))
def _dado_importada_com_email(
    email: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    fqdn = _fqdn_de(email.rsplit("@", 1)[-1])
    if is_test_free_email(fqdn):
        return  # a T1 não cria vínculo para provedor gratuito
    _propose(t3, db_session, run, clock.now(), fqdn, DomainSource.IMPORT_EMAIL)


@given(
    parsers.re(
        r'^o cadastro da Receita informa o domínio de e-mail "(?P<dominio>[^"]*)" '
        r"do tipo (?P<tipo>[A-Z_]+)"
        r"(?: presente em (?P<raizes>\d+) raízes)?$"
    )
)
def _dado_cadastro_informa_dominio(
    dominio: str,
    tipo: str,
    raizes: str | None,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    company = _main_row(t3, db_session, run)
    kind = EmailDomainKind(tipo)
    fqdn = _fqdn_de(dominio)
    record = RegistryRecordUpsert(
        cnpj=company.cnpj,
        status=RegistryStatus.ACTIVE,
        status_date=None,
        is_head=cnpj_is_head(company.cnpj),
        legal_nature_code=None,
        cnae_main=None,
        email_domain=fqdn,
        email_domain_kind=kind,
        snapshot=REGISTRY_SNAPSHOT,
    )
    run(registry_repo.bulk_upsert_registry_records(db_session, [record], now=clock.now()))
    run(
        registry_repo.set_email_domain_stats(
            db_session, email_domain=fqdn, root_count=int(raizes or 1), kind=kind
        )
    )


@given(parsers.re(r'^a empresa tem o contato de e-mail "(?P<valor>[^"]*)" de origem REGISTRY$'))
def _dado_contato_de_registry(
    valor: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    normalized = normalize_email(valor)
    assert normalized is not None, "e-mail inválido no cenário"
    contact = ContactUpsert(
        type=ContactType.EMAIL,
        normalized_value=normalized,
        origin=ContactOrigin.REGISTRY,
        company_id=t3.main_id(),
    )
    run(contacts_repo.upsert_contact(db_session, contact, pepper=TEST_PEPPER, now=clock.now()))


@given(parsers.re(r"^não existe registro do cadastro da Receita para a empresa$"))
def _dado_sem_registro_da_receita(
    t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    company = _main_row(t3, db_session, run)
    record = run(registry_repo.get_registry_record(db_session, company.cnpj))
    assert record is None, "a empresa tem registro do cadastro da Receita"


@given(parsers.re(r'^"(?P<dominio>[^"]*)" está na lista de provedores gratuitos de e-mail$'))
def _dado_provedor_gratuito(dominio: str) -> None:
    assert is_test_free_email(dominio), f"{dominio} fora da lista de teste"


@given(
    parsers.re(
        r'^o domínio "(?P<dominio>[^"]*)" está na blocklist com categoria (?P<categoria>[A-Z_]+)$'
    )
)
def _dado_na_blocklist(dominio: str, categoria: str) -> None:
    assert build_test_blocklist().category_of(dominio) == BlockCategory(categoria)


@given(parsers.re(r'^o domínio "(?P<fqdn>[^"]*)" está marcado como compartilhado$'))
def _dado_dominio_compartilhado(
    fqdn: str, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    domain_id = _domain_id(db_session, run, fqdn)
    run(domains_repo.mark_shared(db_session, domain_id, SharedReason.MANUAL, now=clock.now()))


@given(
    parsers.re(
        r'^o candidato "(?P<fqdn>[^"]*)" de origem (?P<origem>[A-Z_]+)'
        r'(?: para a empresa de CNPJ "(?P<cnpj>[^"]*)")?$'
    )
)
def _dado_candidato(fqdn: str, origem: str, cnpj: str | None, t3: T3World) -> None:
    source = DomainSource(origem)
    t3.candidate = Candidate(fqdn=fqdn, source=source, kind=_kind_for(source))
    t3.candidate_company_id = t3.company_id_of(cnpj) if cnpj else None


@given(
    parsers.re(r'^a empresa de CNPJ "(?P<cnpj>[^"]*)" tem vínculo CONFIRMED com "(?P<fqdn>[^"]*)"$')
)
def _dado_vinculo_confirmado_por_cnpj(
    cnpj: str,
    fqdn: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    company_id = t3.company_id_of(cnpj)
    _decide(
        db_session, run, clock.now(), company_id, fqdn,
        source=DomainSource.INFORMED, status=DomainLinkStatus.CONFIRMED,
        decided_by=DecidedBy.RULE, reasons=("CNPJ_EXACT",), rule_version=RULE_VERSION,
    )  # fmt: skip
    _recompute(db_session, run, clock.now(), company_id)


@given(parsers.re(r'^a empresa tem vínculo REJECTED com "(?P<fqdn>[^"]*)" decidido por HUMAN$'))
def _dado_vinculo_rejeitado_por_humano(
    fqdn: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    _decide(
        db_session, run, clock.now(), t3.main_id(), fqdn,
        source=DomainSource.INFORMED, status=DomainLinkStatus.REJECTED,
        decided_by=DecidedBy.HUMAN,
    )  # fmt: skip


@given(
    parsers.re(
        r'^a empresa tem vínculo CANDIDATE de origem (?P<source>[A-Z_]+) com "(?P<fqdn>[^"]*)" '
        r"criado há (?P<n>\d+) dias$"
    )
)
def _dado_candidato_de_origem_forte_ha(
    source: str,
    fqdn: str,
    n: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    # Vínculo sem decisão (`decided_by` nulo), criado no passado relativo ao relógio falso.
    _propose(
        t3,
        db_session,
        run,
        clock.now() - timedelta(days=int(n)),
        _fqdn_de(fqdn),
        DomainSource(source),
    )


@given(parsers.re(r"^a etapa DOMAIN_FREE da empresa já foi concluída com a regra atual$"))
def _dado_etapa_free_concluida_com_regra_atual(
    t3: T3World,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    # `updated_at` no instante da regra atual (R1 iii): vale mesmo com o relógio falso antes dela.
    if t3.job_id is None and ctx.job_id is None:
        create_scenario_job(ctx, db_session, run, clock.now(), options=JobOptions())
    job_id = t3.job_id or ctx.job_id
    db_session.add(
        JobItemRow(
            id=uuid.uuid4(),
            job_id=job_id,
            company_id=t3.main_id(),
            step=Step.DOMAIN_FREE,
            status=JobItemStatus.DONE,
            priority=0,
            created_at=RULE_VERSION_SINCE,
            updated_at=RULE_VERSION_SINCE,
        )
    )
    run(db_session.flush())


@given(
    parsers.re(
        r"^(?P<n>\d+) empresas de raízes distintas têm vínculo CONFIRMED por RULE "
        r'com "(?P<fqdn>[^"]*)"$'
    )
)
def _dado_empresas_de_raizes_distintas(
    n: str,
    fqdn: str,
    make_company: Callable[..., CompanyRow],
    cnpj_factory: Any,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    for index in range(int(n)):
        company = make_company(name=f"Empresa de raiz {index}", cnpj=cnpj_factory.numeric())
        _decide(
            db_session, run, clock.now(), company.id, fqdn,
            source=DomainSource.INFORMED, status=DomainLinkStatus.CONFIRMED,
            decided_by=DecidedBy.RULE, reasons=("CNPJ_EXACT",),
        )  # fmt: skip
        _recompute(db_session, run, clock.now(), company.id)


@given(
    parsers.re(
        r"^a empresa tem vínculo REVIEW_REQUIRED de origem (?P<origem>[A-Z_]+) "
        r'com "(?P<fqdn>[^"]*)" avaliado com a fixture "(?P<fixture>[^"]*)"$'
    )
)
def _dado_revisao_avaliado_com_fixture(
    origem: str,
    fqdn: str,
    fixture: str,
    t3: T3World,
    fakes: Fakes,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
    evaluator: CandidateEvaluator,
) -> None:
    register_site(fakes.fetcher, fqdn, fixture)
    source = DomainSource(origem)
    company = _main_row(t3, db_session, run)
    candidate = Candidate(fqdn=fqdn, source=source, kind=_kind_for(source))
    t3.eval_result = run(evaluator.evaluate(company, candidate))
    _recompute(db_session, run, clock.now(), company.id)
    link = pick_link(run(links_of(db_session, company.id, fqdn)))
    assert link is not None, f"nenhum vínculo com {fqdn} foi criado"
    assert link.status == DomainLinkStatus.REVIEW_REQUIRED, f"vínculo {fqdn} não ficou em revisão"


@given(
    parsers.re(
        r'^a empresa tem vínculo REVIEW_REQUIRED com "(?P<fqdn>[^"]*)" '
        r'pelo motivo "(?P<motivo>[^"]*)"$'
    )
)
def _dado_revisao_por_motivo(
    fqdn: str,
    motivo: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _decide(
        db_session, run, clock.now(), t3.main_id(), fqdn,
        source=DomainSource.HEURISTIC, status=DomainLinkStatus.REVIEW_REQUIRED,
        decided_by=DecidedBy.RULE, reasons=("NAME_COMPATIBLE", "WEAK_ORIGIN", motivo),
    )  # fmt: skip
    _recompute(db_session, run, clock.now(), t3.main_id())


@given(parsers.re(r'^a busca devolve a fixture "(?P<nome>[^"]*)"$'))
def _dado_busca_devolve(nome: str, fakes: Fakes) -> None:
    payload = json.loads((FIXTURES_T3 / "brave" / nome).read_text(encoding="utf-8"))
    fakes.search.set_default(parse_brave_response(payload))


@given(parsers.re(r"^a busca falha com (?P<falha>.+)$"))
def _dado_busca_falha(falha: str, fakes: Fakes) -> None:
    fakes.search.fail_next(_erro_de_busca(falha))


@given(parsers.re(r'^o LLM responde com a fixture "(?P<nome>[^"]*)"$'))
def _dado_llm_responde(nome: str, t3: T3World) -> None:
    t3.replay = ReplayLlmClient.from_file(FIXTURES_T3 / "llm" / nome)
    t3.matcher.target = LlmCompanyMatcher(t3.replay, model="modelo-de-teste")


# ---------------------------------------------------------------- Então comuns (T3-04)


async def _vinculos_da_empresa(
    session: AsyncSession, company_id: uuid.UUID
) -> list[CompanyDomainRow]:
    await session.flush()
    session.expire_all()
    stmt = select(CompanyDomainRow).where(CompanyDomainRow.company_id == company_id)
    return list((await session.execute(stmt)).scalars().all())


async def _vinculo_relido(session: AsyncSession, link: CompanyDomainRow) -> CompanyDomainRow:
    await session.flush()
    await session.refresh(link)
    return link


async def _empresa_relida(session: AsyncSession, company_id: uuid.UUID) -> CompanyRow:
    await session.flush()
    session.expire_all()
    row = await companies_repo.get_company(session, company_id)
    assert row is not None, "empresa sumiu do banco"
    return row


def _empresa_do_vinculo(t3: T3World) -> uuid.UUID:
    """A empresa avaliada no cenário: a do CNPJ do candidato, senão a principal."""
    return t3.candidate_company_id or t3.main_id()


def _escolhe_vinculo(
    links: list[CompanyDomainRow], origem: str | None, tipo: str | None
) -> CompanyDomainRow | None:
    filtrados = [
        link
        for link in links
        if (origem is None or link.source == DomainSource(origem))
        and (tipo is None or link.kind == DomainLinkKind(tipo))
    ]
    return pick_link(filtrados)


def _confere_vinculo(
    link: CompanyDomainRow | None, fqdn: str, status: str, decidor: str | None = None
) -> None:
    assert link is not None, f"nenhum vínculo com {fqdn} foi criado"
    assert link.status == DomainLinkStatus(status), (
        f"vínculo com {fqdn} está {link.status}, esperado {status}"
    )
    if status == DomainLinkStatus.CANDIDATE:
        assert link.decided_by is None, f"CANDIDATE com decisão em {fqdn}"
    if decidor is not None:
        assert link.decided_by == DecidedBy(decidor), (
            f"vínculo com {fqdn} decidido por {link.decided_by}, esperado {decidor}"
        )


@then(
    parsers.re(
        r'^o vínculo com "(?P<fqdn>[^"]*)" (?:fica|continua) (?P<status>[A-Z_]+)'
        r"(?: com origem (?P<origem>[A-Z_]+))?(?: e tipo (?P<tipo>[A-Z_]+))?"
        r"(?: e decidido por (?P<decidor>[A-Z_]+))?$"
    )
)
def _entao_vinculo_fica(
    fqdn: str,
    status: str,
    origem: str | None,
    tipo: str | None,
    decidor: str | None,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    links = run(links_of(db_session, _empresa_do_vinculo(t3), _fqdn_de(fqdn)))
    link = _escolhe_vinculo(links, origem, tipo)
    _confere_vinculo(link, fqdn, status, decidor)
    t3.last_link = link


@then(parsers.re(r'^o vínculo com "(?P<fqdn>[^"]*)" não fica CONFIRMED$'))
def _entao_vinculo_nao_confirmado(
    fqdn: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    links = run(links_of(db_session, _empresa_do_vinculo(t3), _fqdn_de(fqdn)))
    confirmados = [link for link in links if link.status == DomainLinkStatus.CONFIRMED]
    assert not confirmados, f"vínculo com {fqdn} ficou CONFIRMED"


@then(
    parsers.re(
        r'^o vínculo da empresa de CNPJ "(?P<cnpj>[^"]*)" com "(?P<fqdn>[^"]*)" '
        r"fica (?P<status>[A-Z_]+) com origem (?P<origem>[A-Z_]+)$"
    )
)
def _entao_vinculo_da_empresa_de_cnpj(
    cnpj: str,
    fqdn: str,
    status: str,
    origem: str,
    t3: T3World,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    links = run(links_of(db_session, t3.company_id_of(cnpj), _fqdn_de(fqdn)))
    link = _escolhe_vinculo(links, origem, None)
    _confere_vinculo(link, fqdn, status)
    t3.last_link = link


@then(parsers.re(r"^o vínculo está marcado como herdado(?:: (?P<valor>sim|não))?$"))
def _entao_vinculo_herdado(
    valor: str | None, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert t3.last_link is not None, "nenhum vínculo foi verificado antes deste passo"
    link = run(_vinculo_relido(db_session, t3.last_link))
    esperado = (valor or "sim") == "sim"
    assert link.inherited is esperado, f"herdado={link.inherited}, esperado {esperado}"


@then(parsers.re(r'^os motivos do vínculo incluem "(?P<motivo>[^"]*)"$'))
def _entao_motivos_incluem(
    motivo: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert t3.last_link is not None, "nenhum vínculo foi verificado antes deste passo"
    link = run(_vinculo_relido(db_session, t3.last_link))
    assert motivo in link.reasons, f"motivo {motivo} ausente em {link.reasons}"


@then(parsers.re(r"^nenhum vínculo é criado para a empresa$"))
def _entao_nenhum_vinculo_da_empresa(
    t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    links = run(_vinculos_da_empresa(db_session, _empresa_do_vinculo(t3)))
    assert links == [], f"{len(links)} vínculo(s) criado(s) para a empresa"


@then(parsers.re(r'^nenhum vínculo é criado com "(?P<fqdn>[^"]*)"$'))
def _entao_nenhum_vinculo_com(
    fqdn: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    links = run(links_of(db_session, _empresa_do_vinculo(t3), _fqdn_de(fqdn)))
    assert links == [], f"vínculo criado com {fqdn}"


@then(parsers.re(r"^a empresa (?:fica|continua) com estado de domínio (?P<estado>[A-Z_]+)$"))
def _entao_estado_da_empresa(
    estado: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    row = run(_empresa_relida(db_session, t3.main_id()))
    assert row.domain_state == CompanyDomainState(estado), (
        f"estado de domínio {row.domain_state}, esperado {estado}"
    )


@then(parsers.re(r"^a etapa termina como (?P<outcome>SKIPPED|DONE)$"))
def _entao_etapa_termina_como(outcome: str, ctx: ScenarioState) -> None:
    assert ctx.error is None, f"a etapa falhou com {type(ctx.error).__name__}"
    assert ctx.result is not None, "a etapa não devolveu resultado"
    assert ctx.result.outcome == StepOutcome(outcome)


@then(parsers.re(r'^a etapa termina com erro (?P<tipo>retentável|definitivo) "(?P<codigo>[^"]*)"$'))
def _entao_etapa_termina_com_erro(tipo: str, codigo: str, ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, AppError), "a etapa não terminou com erro da aplicação"
    assert ctx.error.code == codigo, f"código {ctx.error.code}, esperado {codigo}"
    assert ctx.error.retryable is (tipo == "retentável")


@then(parsers.re(r"^a etapa termina aguardando orçamento$"))
def _entao_etapa_aguarda_orcamento(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, BudgetExceededError), "a etapa não parou por orçamento"


@then(parsers.re(r"^nenhuma página foi buscada$"))
def _entao_nenhuma_pagina(fakes: Fakes) -> None:
    assert fakes.fetcher.calls == [], f"{len(fakes.fetcher.calls)} página(s) buscada(s)"


@then(parsers.re(r'^nenhuma página de "(?P<fqdn>[^"]*)" foi buscada$'))
def _entao_nenhuma_pagina_de(fqdn: str, fakes: Fakes) -> None:
    hosts = {urlsplit(url).hostname for url in fakes.fetcher.calls}
    if fqdn.strip().lower().startswith("www."):
        # Host dito com `www.`: confere só esse host (o canônico pode ter sido lido antes).
        proibido = fqdn.strip().lower()
        assert proibido not in hosts, f"página de {proibido} buscada"
        return
    dominio = _fqdn_de(fqdn)
    assert dominio not in hosts, f"página de {dominio} buscada"
    assert f"www.{dominio}" not in hosts, f"página de www.{dominio} buscada"


@then(parsers.re(r'^as homes pedidas para "(?P<fqdn>[^"]*)" foram, nesta ordem:$'))
def _entao_homes_pedidas_em_ordem(fqdn: str, datatable: list[list[str]], fakes: Fakes) -> None:
    dominio = _fqdn_de(fqdn)
    _cabecalho, *linhas = datatable
    esperadas = [linha[0] for linha in linhas]
    pedidas: list[str] = []
    for url in fakes.fetcher.calls:
        partes = urlsplit(url)
        if partes.path in ("", "/") and partes.hostname in (dominio, f"www.{dominio}"):
            pedidas.append(url)
    assert pedidas == esperadas, f"homes pedidas {pedidas}, esperadas {esperadas}"


@then(parsers.re(r"^nenhuma reserva de orçamento foi pedida$"))
def _entao_nenhuma_reserva(fakes: Fakes) -> None:
    assert fakes.budget.charges == [], "houve reserva de orçamento"
    assert fakes.budget.denied == [], "houve pedido de reserva negado"


@then(parsers.re(r"^exatamente (?P<n>\d+) chamadas? de busca (?:foi|foram) feitas?$"))
def _entao_n_chamadas_de_busca(n: str, fakes: Fakes) -> None:
    assert len(fakes.search.calls) == int(n), f"{len(fakes.search.calls)} chamada(s) de busca"


@then(parsers.re(r"^nenhuma chamada de busca foi feita$"))
def _entao_nenhuma_chamada_de_busca(fakes: Fakes) -> None:
    assert fakes.search.calls == [], f"{len(fakes.search.calls)} chamada(s) de busca"


@then(parsers.re(r'^o contador "(?P<chave>[^"]*)" do resultado da etapa vale (?P<n>\d+)$'))
def _entao_contador_vale(chave: str, n: str, t3: T3World, ctx: ScenarioState) -> None:
    assert chave in COUNTER_KEYS, f"contador fora do catálogo: {chave}"
    if t3.eval_result is not None:
        counters = t3.eval_result.counters
    elif ctx.result is not None:
        counters = ctx.result.counters
    else:
        counters = {}
    assert counters.get(chave, 0) == int(n), f"{chave} = {counters.get(chave, 0)}, esperado {n}"


@then(parsers.re(r'^o valor "(?P<valor>[^"]*)" não aparece no log$'))
def _entao_valor_fora_do_log(valor: str, log_lines: list[str]) -> None:
    assert not any(valor in line for line in log_lines), "valor apareceu no log"


@then(parsers.re(r'^o log registra o evento "(?P<evento>[^"]*)"$'))
def _entao_log_registra_evento(evento: str, log_lines: list[str]) -> None:
    eventos = [json.loads(line).get("event") for line in log_lines]
    assert evento in eventos, f"evento {evento} ausente do log"
