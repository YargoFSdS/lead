"""Stubs dos caminhos fixos (spec 00, §5.9; R23 parcial, R27 base).

Os módulos são importados dentro de cada teste (`importlib`), para que o pytest reporte
o símbolo ausente no próprio teste e não derrube a coleção inteira.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import io
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

import pytest

from app.core.clock import FrozenClock
from app.core.db import create_engine, create_session_factory
from app.core.settings import Settings
from app.core.tariffs import load_tariffs
from app.domain.deps import Deps
from app.domain.enums import Step, StepOutcome
from app.domain.models import JobOptions, StepContext
from app.domain.pipeline import DEFAULT_NEXT
from app.providers.fakes import (
    FakeBudgetGate,
    FakeCompanyMatcher,
    FakeContactClassifier,
    FakeDnsResolver,
    FakeEmailVerifier,
    FakePageFetcher,
    FakeRateLimits,
    FakeReviewApplier,
    FakeSearchProvider,
    FakeSuppressionChecker,
)

ROOT = Path(__file__).resolve().parents[3]
URL = "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _deps() -> Deps:
    settings = Settings(_env_file=None)
    clock = FrozenClock(NOW)
    tariffs = load_tariffs(ROOT / "tests" / "fixtures" / "f0" / "tariffs_teste.toml")
    return Deps(
        settings=settings,
        clock=clock,
        session_factory=create_session_factory(create_engine(URL)),
        tariffs=tariffs,
        search=FakeSearchProvider(),
        matcher=FakeCompanyMatcher(),
        email_verifier=FakeEmailVerifier(),
        fetcher=FakePageFetcher(),
        dns=FakeDnsResolver(),
        classifier=FakeContactClassifier(),
        suppression=FakeSuppressionChecker(),
        budget=FakeBudgetGate(tariffs, clock),
        rate_limits=FakeRateLimits(),
        review_applier=FakeReviewApplier(),
    )


def _modulo(caminho: str) -> ModuleType:
    return importlib.import_module(caminho)


def _ctx(step: Step) -> StepContext:
    return StepContext(
        job_id=uuid4(),
        job_item_id=uuid4(),
        company_id=uuid4(),
        step=step,
        options=JobOptions(),
        attempt=1,
    )


def _executa(resultado: Any) -> Any:
    """Executa a corrotina devolvida por um stub async; devolve o resultado de stubs síncronos."""
    if inspect.isawaitable(resultado):
        return asyncio.run(resultado)
    return resultado


# (módulo, símbolo, trilha, chamada: (função, deps) -> resultado)
N_STUBS: list[tuple[str, str, str, Callable[[Callable[..., Any], Deps], Any]]] = [
    (
        "app.services.ingestion.importer",
        "import_companies",
        "T1",
        lambda f, d: f(d, stream=io.BytesIO(b""), filename="x.csv"),
    ),
    (
        "app.services.ingestion.importer",
        "import_review_decisions",
        "T1",
        lambda f, d: f(d, stream=io.BytesIO(b""), filename="x.csv"),
    ),
    (
        "app.services.registry.loader",
        "load_registry",
        "T2",
        lambda f, d: f(d, directory=Path("."), snapshot="2026-12"),
    ),
    (
        "app.services.domain_discovery.evaluation",
        "evaluate_domains",
        "T3",
        lambda f, d: f(d, golden=Path("golden.csv")),
    ),
    ("app.providers.search.factory", "build_search_provider", "T3", lambda f, d: f(d.settings)),
    ("app.providers.llm.factory", "build_company_matcher", "T3", lambda f, d: f(d.settings)),
    ("app.services.scoring.score", "score_contact", "T5", lambda f, d: f(None)),
    ("app.providers.email.factory", "build_email_verifier", "T6", lambda f, d: f(d.settings)),
    ("app.services.phone_validation.validator", "validate_phone", "T6", lambda f, d: f("")),
    (
        "app.worker.estimate",
        "estimate_job",
        "T7",
        lambda f, d: f(d, import_id=uuid4(), max_companies=None, options=JobOptions()),
    ),
    (
        "app.services.review.decisions",
        "apply_review_decisions",
        "T8",
        lambda f, d: f(None, (), now=NOW),
    ),
]


@pytest.mark.parametrize(("caminho", "nome", "trilha", "chamada"), N_STUBS)
def test_stub_nao_implementado_levanta_com_prefixo_da_trilha(
    caminho: str, nome: str, trilha: str, chamada: Callable[[Callable[..., Any], Deps], Any]
) -> None:
    funcao = getattr(_modulo(caminho), nome)
    with pytest.raises(NotImplementedError, match=rf"^{trilha}: ") as info:
        _executa(chamada(funcao, _deps()))
    assert str(info.value) == f"{trilha}: {nome}"


# (módulo, etapa, handler esperado)
PASSAGEM: list[tuple[str, Step]] = [
    ("app.services.domain_discovery.free_handler", Step.DOMAIN_FREE),
    ("app.services.domain_discovery.paid_handler", Step.DOMAIN_PAID),
    ("app.services.crawling.handler", Step.CONTACTS),
    ("app.services.email_validation.free_handler", Step.VALIDATE_FREE),
    ("app.services.email_validation.paid_handler", Step.VALIDATE_PAID),
]


@pytest.mark.parametrize(("caminho", "etapa"), PASSAGEM)
def test_handler_de_passagem_devolve_done_com_proxima_etapa_padrao(
    caminho: str, etapa: Step
) -> None:
    handler = _modulo(caminho).build_handler(_deps())
    assert handler.step is etapa
    resultado = asyncio.run(handler.handle(_ctx(etapa)))
    assert resultado.outcome is StepOutcome.DONE
    assert resultado.next_step is DEFAULT_NEXT[etapa]


def test_handler_registry_tem_etapa_registry() -> None:
    # O efeito ELIGIBLE é conferido com banco em F0-42/F0-43; aqui só a etapa.
    handler = _modulo("app.services.registry.handler").build_handler(_deps())
    assert handler.step is Step.REGISTRY


P_FABRICAS = [
    ("app.providers.http.factory", "build_page_fetcher", FakePageFetcher),
    ("app.providers.dns.factory", "build_dns_resolver", FakeDnsResolver),
    ("app.services.classification.classifier", "build_contact_classifier", FakeContactClassifier),
    (
        "app.services.compliance.suppression",
        "build_suppression_checker",
        FakeSuppressionChecker,
    ),
    ("app.worker.limits", "build_rate_limits", FakeRateLimits),
]


@pytest.mark.parametrize(("caminho", "nome", "tipo"), P_FABRICAS)
def test_fabrica_de_passagem_devolve_o_fake(caminho: str, nome: str, tipo: type) -> None:
    deps = _deps()
    funcao = getattr(_modulo(caminho), nome)
    if nome == "build_page_fetcher":
        fake = funcao(deps.settings, dns=deps.dns, rate_limits=deps.rate_limits, clock=deps.clock)
    elif nome == "build_rate_limits":
        fake = funcao(deps.settings, clock=deps.clock)
    elif nome == "build_suppression_checker":
        fake = funcao(deps.settings, session_factory=deps.session_factory)
    else:
        fake = funcao(deps.settings)
    assert isinstance(fake, tipo)


def test_build_budget_gate_recusa_toda_cobranca_com_custo() -> None:
    deps = _deps()
    funcao = _modulo("app.worker.budget").build_budget_gate
    gate = funcao(
        deps.settings,
        session_factory=deps.session_factory,
        tariffs=deps.tariffs,
        clock=deps.clock,
    )
    assert isinstance(gate, FakeBudgetGate)
    assert asyncio.run(gate.remaining(uuid4())) == Decimal("0")


# (módulo, símbolo, é async, assinatura: nomes na ordem; "*" marca o início dos keyword-only)
ASSINATURAS: list[tuple[str, str, bool, str]] = [
    ("app.services.ingestion.importer", "import_companies", True, "deps, *, stream, filename"),
    (
        "app.services.ingestion.importer",
        "import_review_decisions",
        True,
        "deps, *, stream, filename",
    ),
    ("app.services.registry.loader", "load_registry", True, "deps, *, directory, snapshot"),
    ("app.services.registry.handler", "build_handler", False, "deps"),
    ("app.services.domain_discovery.free_handler", "build_handler", False, "deps"),
    ("app.services.domain_discovery.paid_handler", "build_handler", False, "deps"),
    ("app.services.domain_discovery.evaluation", "evaluate_domains", True, "deps, *, golden"),
    ("app.providers.search.factory", "build_search_provider", False, "settings"),
    ("app.providers.llm.factory", "build_company_matcher", False, "settings"),
    (
        "app.providers.http.factory",
        "build_page_fetcher",
        False,
        "settings, *, dns, rate_limits, clock",
    ),
    ("app.services.crawling.handler", "build_handler", False, "deps"),
    ("app.services.classification.classifier", "build_contact_classifier", False, "settings"),
    ("app.services.scoring.score", "score_contact", False, "data"),
    ("app.providers.dns.factory", "build_dns_resolver", False, "settings"),
    ("app.providers.email.factory", "build_email_verifier", False, "settings"),
    ("app.services.email_validation.free_handler", "build_handler", False, "deps"),
    ("app.services.email_validation.paid_handler", "build_handler", False, "deps"),
    ("app.services.phone_validation.validator", "validate_phone", False, "raw"),
    (
        "app.worker.budget",
        "build_budget_gate",
        False,
        "settings, *, session_factory, tariffs, clock",
    ),
    ("app.worker.limits", "build_rate_limits", False, "settings, *, clock"),
    ("app.worker.estimate", "estimate_job", True, "deps, *, import_id, max_companies, options"),
    ("app.worker.job_state", "cancel_job", True, "deps, job_id"),
    (
        "app.services.compliance.suppression",
        "build_suppression_checker",
        False,
        "settings, *, session_factory",
    ),
    ("app.services.review.decisions", "apply_review_decisions", True, "session, rows, *, now"),
]


def _nomes_da_assinatura(funcao: Callable[..., Any]) -> str:
    partes: list[str] = []
    marcou_kw = False
    for parametro in inspect.signature(funcao).parameters.values():
        if parametro.kind is inspect.Parameter.KEYWORD_ONLY and not marcou_kw:
            partes.append("*")
            marcou_kw = True
        partes.append(parametro.name)
        assert parametro.default is inspect.Parameter.empty
    return ", ".join(partes)


@pytest.mark.parametrize(("caminho", "nome", "assincrona", "esperada"), ASSINATURAS)
def test_assinatura_bate_com_a_tabela_da_spec(
    caminho: str, nome: str, assincrona: bool, esperada: str
) -> None:
    funcao = getattr(_modulo(caminho), nome)
    assert inspect.iscoroutinefunction(funcao) is assincrona
    assert _nomes_da_assinatura(funcao) == esperada


def test_passagem_sem_deps_nao_toca_banco() -> None:
    # Sem deps, PassThroughHandler não toca banco: é o caso dos outros cinco stubs.
    from app.services._stub import PassThroughHandler

    handler = PassThroughHandler(Step.REGISTRY)
    assert handler.step is Step.REGISTRY
    resultado = asyncio.run(handler.handle(_ctx(Step.REGISTRY)))
    assert resultado.next_step is DEFAULT_NEXT[Step.REGISTRY]


def test_run_worker_com_stop_acionado_retorna_sem_dormir() -> None:
    from app.worker.runner import run_worker

    deps = _deps()
    stop = asyncio.Event()
    stop.set()
    asyncio.run(run_worker(deps, {}, stop=stop))
    assert isinstance(deps.clock, FrozenClock)
    assert deps.clock.slept == []


@pytest.mark.parametrize(
    ("nome", "esperada"),
    [("run_until_idle", "deps, handlers, *, max_items"), ("run_worker", "deps, handlers, *, stop")],
)
def test_assinatura_do_worker_bate_com_a_tabela_da_spec(nome: str, esperada: str) -> None:
    funcao = getattr(_modulo("app.worker.runner"), nome)
    assert inspect.iscoroutinefunction(funcao)
    nomes: list[str] = []
    for parametro in inspect.signature(funcao).parameters.values():
        if parametro.kind is inspect.Parameter.KEYWORD_ONLY and "*" not in nomes:
            nomes.append("*")
        nomes.append(parametro.name)
    assert ", ".join(nomes) == esperada


def test_dockerfile_producao_nao_herda_app_env_aberto() -> None:
    texto = (Path(__file__).parents[3] / "Dockerfile").read_text()
    final_producao = texto.split("FROM base AS final-false", 1)[1]
    assert "ENV APP_ENV=production" in final_producao
    assert "FROM final-${INSTALL_DEV}" in final_producao
    assert "ENV APP_ENV" not in texto.split("FROM base AS final-false", 1)[0]
