"""`run_search` com Postgres real e fakes (spec 03, R33–R37, R39, R56; plano T3-42)."""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from app.core.errors import (
    BudgetExceededError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    RetryableError,
)
from app.domain.constants import OPERATION_SEARCH
from app.domain.deps import Deps
from app.domain.enums import DomainLinkStatus, Step
from app.domain.models import JobOptions, SearchResult, StepContext
from app.repositories.models import CompanyRow
from app.services.domain_discovery.evaluator import CandidateEvaluator
from app.services.domain_discovery.search_flow import SearchOutcome, run_search
from app.services.domain_discovery.step_common import TimeBudget
from tests.acceptance.t3.conftest import (
    NamedSearch,
    build_test_blocklist,
    is_test_free_email,
)
from tests.conftest import Fakes
from tests.fixtures.t3.banco import all_text, links_of
from tests.fixtures.t3.sites import register_site

Run = Callable[..., Any]
CNPJ = "11222333000181"  # o das fixtures de site "com_cnpj_exato"
SENTINEL_TITLE = "TITULO-SENTINELA-9f3"
SENTINEL_SNIPPET = "DESCRICAO-SENTINELA-7c1"


@pytest.fixture
def company(make_company: Callable[..., CompanyRow]) -> CompanyRow:
    return make_company(name="Empresa Exemplo Ltda", cnpj=CNPJ, city="Niterói", state="RJ")


def _ctx(company: CompanyRow, *, attempt: int = 1) -> StepContext:
    return StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=company.id,
        step=Step.DOMAIN_PAID,
        options=JobOptions(),
        attempt=attempt,
    )


def _results(*hosts: str) -> list[SearchResult]:
    return [
        SearchResult(
            position=i,
            url=f"https://{host}/pagina?x=1",
            title=SENTINEL_TITLE,
            snippet=SENTINEL_SNIPPET,
        )
        for i, host in enumerate(hosts, 1)
    ]


def _search(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    *,
    attempt: int = 1,
    budget: TimeBudget | None = None,
) -> SearchOutcome:
    return run(
        run_search(
            deps,
            _ctx(company, attempt=attempt),
            company,
            evaluator=evaluator,
            blocklist=build_test_blocklist(),
            is_free_email=is_test_free_email,
            budget=budget or TimeBudget(deps.clock),
        )
    )


def _events(log_lines: list[str], name: str) -> list[dict[str, Any]]:
    parsed = [json.loads(line) for line in log_lines]
    return [item for item in parsed if item.get("event") == name]


@pytest.fixture
def search_named(deps: Deps) -> NamedSearch:
    assert isinstance(deps.search, NamedSearch)
    return deps.search


def test_chamada_dentro_de_charge_e_do_limite_do_provedor(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow,
    search_named: NamedSearch,
) -> None:  # fmt: skip
    outcome = _search(run, deps, evaluator, company)

    assert outcome.searched is True
    assert outcome.counters["search.requests"] == 1
    assert len(search_named.charge_at_call) == 1
    charge = search_named.charge_at_call[0]
    assert charge is not None
    assert (charge.provider, charge.operation, charge.units) == ("brave", OPERATION_SEARCH, 1)
    assert ("provider", "brave") in fakes.rate_limits.events
    assert fakes.search.calls == [("Empresa Exemplo Niterói RJ", 10)]


def test_orcamento_esgotado_nao_chama_a_busca(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow
) -> None:
    fakes.budget.set_limit(Decimal("0"))

    with pytest.raises(BudgetExceededError):
        _search(run, deps, evaluator, company)

    assert fakes.search.calls == []


def test_erro_de_provedor_propaga_com_custo_zero(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow
) -> None:
    fakes.search.fail_next(ProviderPermanentError("", error_code="SEARCH_BAD_REQUEST"))

    with pytest.raises(ProviderPermanentError):
        _search(run, deps, evaluator, company)

    assert fakes.budget.spent_usd == 0
    assert fakes.rate_limits.deferred == []


def test_429_com_retry_after_adia_o_provedor_e_relanca(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow
) -> None:
    erro = ProviderRateLimitedError("", error_code="SEARCH_RATE_LIMITED", retry_after_seconds=7)
    fakes.search.fail_next(erro)

    with pytest.raises(ProviderRateLimitedError) as info:
        _search(run, deps, evaluator, company)

    assert info.value is erro
    assert fakes.rate_limits.deferred == [("brave", 7)]


def test_429_sem_retry_after_nao_adia(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow
) -> None:
    fakes.search.fail_next(ProviderRateLimitedError("", error_code="SEARCH_RATE_LIMITED"))

    with pytest.raises(ProviderRateLimitedError):
        _search(run, deps, evaluator, company)

    assert fakes.rate_limits.deferred == []


def test_segunda_consulta_so_quando_a_primeira_nao_deixa_candidato(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow
) -> None:
    deps.settings.max_searches_per_company = 2
    fakes.search.add_results("niterói", _results("rede-social.example"))
    fakes.search.add_results("cnpj", _results("vazio.example"))

    outcome = _search(run, deps, evaluator, company)

    assert [q for q, _ in fakes.search.calls] == [
        "Empresa Exemplo Niterói RJ",
        '"Empresa Exemplo" CNPJ 11.222.333/0001-81',
    ]
    assert outcome.counters["search.requests"] == 2
    assert fakes.fetcher.calls  # o candidato da segunda consulta foi avaliado


def test_primeira_consulta_com_candidato_dispensa_a_segunda(
    run: Run, deps: Deps, evaluator: CandidateEvaluator, fakes: Fakes, company: CompanyRow
) -> None:
    deps.settings.max_searches_per_company = 2
    fakes.search.set_default(_results("alfa.example"))

    outcome = _search(run, deps, evaluator, company)

    assert len(fakes.search.calls) == 1
    assert outcome.counters["search.requests"] == 1


def test_para_no_primeiro_confirmado(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
    db_session: Any,
) -> None:
    register_site(fakes.fetcher, "certo.example", "com_cnpj_exato")
    register_site(fakes.fetcher, "outro.example", "com_cnpj_exato")
    fakes.search.set_default(_results("certo.example", "outro.example"))

    company_id = company.id
    _search(run, deps, evaluator, company)

    statuses = [link.status for link in run(links_of(db_session, company_id, "certo.example"))]
    assert statuses
    assert set(statuses) == {DomainLinkStatus.CONFIRMED}
    assert run(links_of(db_session, company_id, "outro.example")) == []
    assert not any("outro.example" in url for url in fakes.fetcher.calls)


def test_candidato_transitorio_e_descartado_com_log(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
    db_session: Any,
    log_lines: list[str],
) -> None:
    from app.domain.enums import FetchStatus

    fakes.fetcher.add_status("https://instavel.example/", FetchStatus.TIMEOUT)
    fakes.fetcher.add_status("http://instavel.example/", FetchStatus.TIMEOUT)
    fakes.search.set_default(_results("instavel.example"))

    outcome = _search(run, deps, evaluator, company)

    assert outcome.searched is True
    assert run(links_of(db_session, company.id, "instavel.example")) == []
    assert _events(log_lines, "domain.candidate_transient")


def test_titulo_e_descricao_nao_chegam_ao_banco_nem_ao_log(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
    db_session: Any,
    log_lines: list[str],
) -> None:
    register_site(fakes.fetcher, "certo.example", "com_cnpj_exato")
    fakes.search.set_default(_results("certo.example"))

    _search(run, deps, evaluator, company)

    texto = run(all_text(db_session)) + "\n".join(log_lines)
    assert SENTINEL_TITLE not in texto
    assert SENTINEL_SNIPPET not in texto
    assert "/pagina" not in texto


def test_orcamento_de_tempo_antes_de_qualquer_busca_na_tentativa_1_levanta(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
) -> None:
    budget = TimeBudget(deps.clock, seconds=10)
    deps.clock.advance(11)  # type: ignore[attr-defined]

    with pytest.raises(RetryableError) as info:
        _search(run, deps, evaluator, company, attempt=1, budget=budget)

    assert info.value.code == "DOMAIN_TIME_BUDGET"
    assert fakes.search.calls == []


def test_orcamento_de_tempo_na_ultima_tentativa_nao_levanta(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
) -> None:
    budget = TimeBudget(deps.clock, seconds=10)
    deps.clock.advance(11)  # type: ignore[attr-defined]

    outcome = _search(run, deps, evaluator, company, attempt=3, budget=budget)

    assert outcome.stopped_by_time is True
    assert outcome.searched is False
    assert fakes.search.calls == []


def test_orcamento_de_tempo_depois_de_busca_respondida_para_sem_levantar(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
    log_lines: list[str],
) -> None:
    deps.settings.max_searches_per_company = 2  # só o tempo impede a segunda consulta
    budget = TimeBudget(deps.clock, seconds=10)
    fakes.search.set_default([])
    inner = fakes.search.search

    async def busca_lenta(query: str, *, limit: int = 10) -> list[SearchResult]:
        deps.clock.advance(11)  # type: ignore[attr-defined]
        return await inner(query, limit=limit)

    fakes.search.search = busca_lenta  # type: ignore[method-assign]

    outcome = _search(run, dataclasses.replace(deps), evaluator, company, attempt=1, budget=budget)

    assert outcome.searched is True
    assert outcome.stopped_by_time is True
    assert outcome.counters["search.requests"] == 1
    assert _events(log_lines, "domain.time_budget_gave_up")


def test_orcamento_de_tempo_entre_candidatos_para_com_candidatos_restantes(
    run: Run,
    deps: Deps,
    evaluator: CandidateEvaluator,
    fakes: Fakes,
    company: CompanyRow,
    log_lines: list[str],
) -> None:
    budget = TimeBudget(deps.clock, seconds=10)
    fakes.search.set_default(_results("alfa.example", "beta.example"))
    inner = fakes.search.search

    async def busca_lenta(query: str, *, limit: int = 10) -> list[SearchResult]:
        deps.clock.advance(11)  # type: ignore[attr-defined]
        return await inner(query, limit=limit)

    fakes.search.search = busca_lenta  # type: ignore[method-assign]

    outcome = _search(run, deps, evaluator, company, attempt=1, budget=budget)

    assert outcome.stopped_by_time is True
    assert outcome.searched is True
    assert _events(log_lines, "domain.time_budget_gave_up")[0]["candidates_left"] == 2
    assert fakes.fetcher.calls == []
