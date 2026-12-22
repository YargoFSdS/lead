"""R30, R34: elegibilidade, exclusão, releitura e resultado da etapa CONTACTS (T4-39)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.core.clock import FrozenClock
from app.core.errors import AppError, ConfigError, RetryableError
from app.core.settings import Settings
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS
from app.domain.enums import Step, StepOutcome
from app.domain.models import JobOptions, StepContext, StepResult
from app.services.crawling import handler
from app.services.crawling.crawler import CrawlResult, CrawlStatus
from app.services.crawling.handler import ContactsStepHandler
from app.services.crawling.queries import DomainTarget
from tests.unit.t4._handler_fakes import (
    FakeCrawler,
    Recorder,
    make_deps,
    make_domains_repo,
    make_queries,
    result,
    target,
)

Build = Callable[..., tuple[ContactsStepHandler, Recorder, FakeCrawler]]


def _ctx(attempt: int = 1) -> StepContext:
    return StepContext(
        job_id=uuid4(),
        job_item_id=uuid4(),
        company_id=uuid4(),
        step=Step.CONTACTS,
        options=JobOptions(),
        attempt=attempt,
    )


@pytest.fixture
def build(monkeypatch: pytest.MonkeyPatch, clock: FrozenClock, settings: Settings) -> Build:
    def make(
        targets: tuple[DomainTarget, ...],
        plan: dict[str, CrawlResult | BaseException],
        **kw: Any,
    ) -> tuple[ContactsStepHandler, Recorder, FakeCrawler]:
        rec = Recorder()
        monkeypatch.setattr(handler, "queries", make_queries(rec, targets, **kw))
        monkeypatch.setattr(handler, "domains_repo", make_domains_repo(rec))
        h = ContactsStepHandler(make_deps(rec, clock, settings))
        crawler = FakeCrawler(rec, plan)
        h._crawler = crawler  # type: ignore[assignment]
        return h, rec, crawler

    return make


def _kinds(rec: Recorder, name: str) -> list[tuple[Any, ...]]:
    return [e for e in rec.events if e[0] == name]


def _log(caplog: pytest.LogCaptureFixture, event: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == event]


# --- SKIPPED -----------------------------------------------------------------------------


async def test_sem_vinculo_confirmado_skipped(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    h, rec, crawler = build((), {}, confirmed=0)
    caplog.set_level(logging.INFO)
    ctx = _ctx()
    res = await h.handle(ctx)
    assert res == StepResult(outcome=StepOutcome.SKIPPED, next_step=Step.VALIDATE_FREE)
    (linha,) = _log(caplog, "crawl.skipped")
    assert linha.reason == "NO_CONFIRMED_DOMAIN"  # type: ignore[attr-defined]
    assert linha.job_id == str(ctx.job_id)  # type: ignore[attr-defined]
    assert linha.company_id == str(ctx.company_id)  # type: ignore[attr-defined]
    assert crawler.calls == []
    assert _kinds(rec, "exclusive") == []


async def test_todos_compartilhados_skipped(build: Build, caplog: pytest.LogCaptureFixture) -> None:
    h, _, crawler = build((), {}, confirmed=2)
    caplog.set_level(logging.INFO)
    res = await h.handle(_ctx())
    assert res.outcome is StepOutcome.SKIPPED
    assert res.next_step is Step.VALIDATE_FREE
    assert _log(caplog, "crawl.skipped")[0].reason == "SHARED_DOMAIN"  # type: ignore[attr-defined]
    assert crawler.calls == []


async def test_todos_frescos_skipped(
    build: Build, clock: FrozenClock, caplog: pytest.LogCaptureFixture
) -> None:
    a, b = target("a.example"), target("b.example")
    fresco = clock.now() - timedelta(days=10)
    h, rec, crawler = build((a, b), {}, crawled_at={a.domain_id: fresco, b.domain_id: fresco})
    caplog.set_level(logging.INFO)
    res = await h.handle(_ctx())
    assert res == StepResult(outcome=StepOutcome.SKIPPED, next_step=Step.VALIDATE_FREE)
    assert _log(caplog, "crawl.skipped")[0].reason == "DOMAIN_FRESH"  # type: ignore[attr-defined]
    assert crawler.calls == []
    assert _kinds(rec, "mark_crawled") == []


async def test_vencido_e_refeito(build: Build, clock: FrozenClock, settings: Settings) -> None:
    a = target("a.example")
    velho = clock.now() - timedelta(days=settings.domain_ttl_days + 1)
    h, _, crawler = build((a,), {"a.example": result()}, crawled_at={a.domain_id: velho})
    res = await h.handle(_ctx())
    assert res.outcome is StepOutcome.DONE
    assert crawler.calls == ["a.example"]


async def test_exatamente_no_limite_da_validade_e_refeito(
    build: Build, clock: FrozenClock, settings: Settings
) -> None:
    # crawled_at + TTL > agora  => fresco; igual a agora não é fresco
    a = target("a.example")
    limite = clock.now() - timedelta(days=settings.domain_ttl_days)
    h, _, crawler = build((a,), {"a.example": result()}, crawled_at={a.domain_id: limite})
    await h.handle(_ctx())
    assert crawler.calls == ["a.example"]


async def test_fresco_na_releitura_nao_chama_o_crawler(build: Build, clock: FrozenClock) -> None:
    a, b = target("a.example"), target("b.example")
    h, rec, crawler = build(
        (a, b),
        {"b.example": result()},
        crawled_at={a.domain_id: clock.now() - timedelta(days=1)},
    )
    res = await h.handle(_ctx())
    assert res.outcome is StepOutcome.DONE  # b foi percorrido
    assert crawler.calls == ["b.example"]
    assert [e[1] for e in _kinds(rec, "mark_crawled")] == [b.domain_id]


# --- DONE por status -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "status",
    [CrawlStatus.CRAWLED, CrawlStatus.ROBOTS_DISALLOWED, CrawlStatus.HOME_UNAVAILABLE],
)
async def test_status_que_marcam_percorrido(build: Build, status: CrawlStatus) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": result(status)})
    res = await h.handle(_ctx())
    assert res.outcome is StepOutcome.DONE
    assert res.next_step is Step.VALIDATE_FREE
    assert res.counters == {"crawl.domains": 1}
    assert [e[1] for e in _kinds(rec, "mark_crawled")] == [a.domain_id]


async def test_needs_js_marca_antes_de_mark_crawled(build: Build) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": result(needs_js=True)})
    res = await h.handle(_ctx())
    assert res.counters == {"crawl.domains": 1, "crawl.needs_js": 1}
    nomes = [e[0] for e in rec.events]
    assert nomes.index("mark_needs_js") < nomes.index("mark_crawled")


async def test_contadores_do_crawl_traduzidos(build: Build) -> None:
    a = target("a.example")
    contadores = {
        "pages_fetched": 3,
        "pages_robots_blocked": 1,
        "pages_failed": 2,
        "pages_offsite_discarded": 4,
    }
    h, _, _ = build((a,), {"a.example": result(counters=contadores)})
    res = await h.handle(_ctx())
    assert res.counters == {
        "crawl.domains": 1,
        "crawl.pages": 3,
        "crawl.robots_blocked": 1,
        "crawl.fetch_errors": 2,
    }


async def test_limita_a_tres_dominios(build: Build) -> None:
    alvos = tuple(target(f"d{i}.example") for i in range(5))
    plan: dict[str, CrawlResult | BaseException] = {t.fqdn: result() for t in alvos}
    h, rec, crawler = build(alvos, plan)
    res = await h.handle(_ctx())
    assert _kinds(rec, "eligible")[0][1] == 3
    assert crawler.calls == ["d0.example", "d1.example", "d2.example"]
    assert res.counters == {"crawl.domains": 3}


# --- falha temporária ----------------------------------------------------------------------


def _temp(retry: float | None = None) -> CrawlResult:
    return result(CrawlStatus.TEMPORARY_FAILURE, retry_after_seconds=retry)


async def test_temporaria_levanta_com_maior_retry_after(build: Build) -> None:
    a, b, c = target("a.example"), target("b.example"), target("c.example")
    h, rec, crawler = build(
        (a, b, c),
        {"a.example": _temp(30.0), "b.example": result(), "c.example": _temp(120.0)},
    )
    with pytest.raises(RetryableError) as info:
        await h.handle(_ctx(attempt=1))
    assert info.value.code == "CRAWL_TEMPORARY_FAILURE"
    assert info.value.retry_after_seconds == 120.0
    # os demais domínios foram percorridos e gravados (H3); o que falhou não recebe mark_crawled
    assert crawler.calls == ["a.example", "b.example", "c.example"]
    assert [e[1] for e in _kinds(rec, "mark_crawled")] == [b.domain_id]


async def test_temporaria_sem_retry_after_informado(build: Build) -> None:
    a = target("a.example")
    h, _, _ = build((a,), {"a.example": _temp(None)})
    with pytest.raises(RetryableError) as info:
        await h.handle(_ctx(attempt=2))
    assert info.value.retry_after_seconds is None


@pytest.mark.parametrize("attempt", [1, 2])
async def test_tentativas_1_e_2_levantam(build: Build, attempt: int) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": _temp()})
    with pytest.raises(RetryableError):
        await h.handle(_ctx(attempt=attempt))
    assert _kinds(rec, "mark_crawled") == []


@pytest.mark.parametrize("attempt", [JOB_ITEM_MAX_ATTEMPTS, JOB_ITEM_MAX_ATTEMPTS + 1])
async def test_ultima_tentativa_desiste_e_devolve_done(
    build: Build, attempt: int, caplog: pytest.LogCaptureFixture
) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": _temp(45.0)})
    caplog.set_level(logging.INFO)
    ctx = _ctx(attempt=attempt)
    res = await h.handle(ctx)
    assert res == StepResult(outcome=StepOutcome.DONE, next_step=Step.VALIDATE_FREE)
    assert "crawl.domains" not in res.counters
    (linha,) = _log(caplog, "crawl.gave_up")
    assert linha.levelno == logging.WARNING
    assert linha.domain_id == str(a.domain_id)  # type: ignore[attr-defined]
    assert linha.attempt == attempt  # type: ignore[attr-defined]
    assert linha.retry_after_seconds == 45.0  # type: ignore[attr-defined]
    assert linha.job_id == str(ctx.job_id)  # type: ignore[attr-defined]
    assert linha.company_id == str(ctx.company_id)  # type: ignore[attr-defined]
    texto = json.dumps({k: str(v) for k, v in vars(linha).items()})
    assert "a.example" not in texto
    assert "http" not in texto
    assert _kinds(rec, "mark_crawled") == []


async def test_desistencia_um_de_dois_conta_so_o_gravado(build: Build) -> None:
    a, b = target("a.example"), target("b.example")
    h, rec, _ = build((a, b), {"a.example": result(), "b.example": _temp()})
    res = await h.handle(_ctx(attempt=3))
    assert res.outcome is StepOutcome.DONE
    assert res.counters["crawl.domains"] == 1
    assert [e[1] for e in _kinds(rec, "mark_crawled")] == [a.domain_id]


async def test_excecao_inesperada_propaga_na_ultima_tentativa(build: Build) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": RuntimeError("boom")})
    with pytest.raises(RuntimeError):
        await h.handle(_ctx(attempt=3))
    assert _kinds(rec, "mark_crawled") == []


async def test_config_error_propaga_sem_captura(build: Build) -> None:
    a, b = target("a.example"), target("b.example")
    erro = ConfigError("", error_code="FETCH_USER_AGENT_NOT_CONFIGURED")
    h, rec, crawler = build((a, b), {"a.example": erro, "b.example": result()})
    with pytest.raises(AppError) as info:
        await h.handle(_ctx(attempt=3))
    assert info.value is erro
    assert crawler.calls == ["a.example"]
    assert _kinds(rec, "mark_crawled") == []


async def test_cancelamento_propaga_sem_marcar(build: Build) -> None:
    a, b = target("a.example"), target("b.example")
    h, rec, _ = build((a, b), {"a.example": result(), "b.example": asyncio.CancelledError()})
    with pytest.raises(asyncio.CancelledError):
        await h.handle(_ctx())
    assert [e[1] for e in _kinds(rec, "mark_crawled")] == [a.domain_id]  # só o já concluído


# --- ordem dos eventos ---------------------------------------------------------------------


async def test_ordem_exclusao_releitura_crawl_gravacao(build: Build, clock: FrozenClock) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": result(needs_js=True)})
    await h.handle(_ctx())
    chave = f"crawl:{a.domain_id}"
    assert rec.events == [
        ("tx_open",),
        ("eligible", 3),
        ("tx_close",),
        ("exclusive", chave),
        ("tx_open",),
        ("get_crawled_at", a.domain_id),
        ("tx_close",),
        ("crawl", "a.example"),
        ("tx_open",),
        ("mark_needs_js", a.domain_id),
        ("mark_crawled", a.domain_id, clock.now()),
        ("tx_close",),
        ("exclusive_end", chave),
    ]
    assert rec.open_tx == 0


async def test_sem_gravacao_em_temporaria(build: Build) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": _temp()})
    with pytest.raises(RetryableError):
        await h.handle(_ctx())
    assert _kinds(rec, "mark_needs_js") == []
    assert _kinds(rec, "mark_crawled") == []


async def test_exclusao_por_dominio_em_sequencia(build: Build) -> None:
    a, b = target("a.example"), target("b.example")
    h, rec, _ = build((a, b), {"a.example": result(), "b.example": result()})
    await h.handle(_ctx())
    marcas = [e for e in rec.events if e[0] in ("exclusive", "exclusive_end")]
    assert marcas == [
        ("exclusive", f"crawl:{a.domain_id}"),
        ("exclusive_end", f"crawl:{a.domain_id}"),
        ("exclusive", f"crawl:{b.domain_id}"),
        ("exclusive_end", f"crawl:{b.domain_id}"),
    ]
