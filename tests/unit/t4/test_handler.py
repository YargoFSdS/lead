"""R30, R34: elegibilidade, exclusão, releitura e resultado da etapa CONTACTS (T4-39)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.core.clock import FrozenClock
from app.core.errors import AppError, ConfigError, RetryableError
from app.core.settings import Settings
from app.domain.constants import JOB_ITEM_MAX_ATTEMPTS
from app.domain.counters import COUNTER_KEYS
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EvidenceKind,
    EvidenceSourceType,
    PageKind,
    Step,
    StepOutcome,
)
from app.domain.models import ContactClassification, JobOptions, StepContext, StepResult
from app.services.contact_extraction.extractor import ExtractionResult, SiteContact
from app.services.crawling import handler
from app.services.crawling.crawler import CrawlResult, CrawlStatus
from app.services.crawling.handler import ContactsStepHandler
from app.services.crawling.queries import DomainTarget
from tests.unit.t4._handler_fakes import (
    FakeClassifier,
    FakeCrawler,
    FakeSuppression,
    Recorder,
    make_contacts_repo,
    make_deps,
    make_domains_repo,
    make_evidence_repo,
    make_queries,
    page,
    result,
    site_contact,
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
        suppressed: set[str] | None = None,
        classes: dict[str, ContactClassification] | None = None,
        boom: set[str] | None = None,
        none_for: set[str] | None = None,
        extracted: dict[str, tuple[SiteContact, ...]] | None = None,
        extraction_counters: dict[str, int] | None = None,
        takes: float = 0.0,
        **kw: Any,
    ) -> tuple[ContactsStepHandler, Recorder, FakeCrawler]:
        rec = Recorder()
        por_url = extracted or {}
        monkeypatch.setattr(handler, "queries", make_queries(rec, targets, **kw))
        monkeypatch.setattr(handler, "domains_repo", make_domains_repo(rec))
        monkeypatch.setattr(handler, "evidence_repo", make_evidence_repo(rec))
        monkeypatch.setattr(handler, "contacts_repo", make_contacts_repo(rec, none_for=none_for))
        monkeypatch.setattr(
            handler,
            "extract_contacts",
            lambda html, *, page_url, **_: ExtractionResult(
                contacts=por_url.get(page_url, ()), counters=extraction_counters or {}
            ),
        )
        deps = make_deps(
            rec,
            clock,
            settings,
            suppression=FakeSuppression(rec, suppressed),
            classifier=FakeClassifier(rec, classes, boom),
        )
        h = ContactsStepHandler(deps)
        crawler = FakeCrawler(rec, plan, clock=clock, takes=takes)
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
        ("site_contact_keys", a.domain_id),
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


# --- T4-40: supressão, classificação, gravação e contadores (R31, R32, R33, R35) -------------

A_URL = "https://a.example/"
B_URL = "https://a.example/contato"


def _um_dominio(
    build: Build, contatos: dict[str, tuple[SiteContact, ...]], **kw: Any
) -> tuple[ContactsStepHandler, Recorder, StepContext]:
    a = target("a.example")
    paginas = tuple(page(url) for url in contatos)
    h, rec, _ = build((a,), {"a.example": result(pages=paginas)}, extracted=contatos, **kw)
    h._deps.settings  # noqa: B018 (garante que deps existe)
    return h, rec, _ctx()


def _repo(h: ContactsStepHandler, nome: str) -> Any:
    return getattr(handler, nome)


async def test_contato_novo_grava_evidencia_e_depois_contato(
    build: Build, clock: FrozenClock, settings: Settings
) -> None:
    c = site_contact("vendas@a.example", excerpt="Vendas: vendas@a.example")
    h, rec, ctx = _um_dominio(
        build,
        {A_URL: (c,)},
        classes={
            "vendas@a.example": ContactClassification(
                department=Department.SALES, confidence=0.9, rule_id="r/vendas"
            )
        },
    )
    res = await h.handle(ctx)
    nomes = [e[0] for e in rec.events]
    assert nomes.index("add_evidence") < nomes.index("upsert_contact")
    ev, now_ev = handler.evidence_repo.calls[0]
    assert ev.kind is EvidenceKind.CONTACT_PUBLISHED
    assert ev.source_type is EvidenceSourceType.PAGE_TEXT
    assert ev.company_id is None
    assert ev.source_url == A_URL
    assert ev.excerpt == "Vendas: vendas@a.example"
    dado, pepper, now_up = handler.contacts_repo.calls[0]
    assert dado.origin is ContactOrigin.SITE
    assert dado.type is ContactType.EMAIL
    assert dado.department is Department.SALES
    assert dado.department_confidence == 0.9
    assert dado.rule_id == "r/vendas"
    assert dado.evidence_id is not None
    assert dado.looks_personal is False
    assert dado.deobfuscated is False
    assert pepper == settings.pepper
    assert now_ev == now_up == clock.now()
    assert res.counters == {
        "crawl.domains": 1,
        "contacts.found": 1,
        "contacts.department.sales": 1,
    }


async def test_sequencia_dentro_da_transacao_e_savepoint(build: Build) -> None:
    c = site_contact("vendas@a.example")
    a_id = None
    h, rec, ctx = _um_dominio(build, {A_URL: (c,)})
    await h.handle(ctx)
    ev = rec.events
    # supressão e classificação antes da transação de gravação; gravação num SAVEPOINT
    i_supr = ev.index(("is_suppressed", ContactType.EMAIL, "vendas@a.example"))
    i_cls = ev.index(("classify", "vendas@a.example"))
    i_keys = next(i for i, e in enumerate(ev) if e[0] == "site_contact_keys")
    assert i_supr < i_cls < i_keys
    assert [e[0] for e in ev[i_keys:]] == [
        "site_contact_keys",
        "sp_open",
        "add_evidence",
        "upsert_contact",
        "sp_release",
        "mark_crawled",
        "tx_close",
        "exclusive_end",
    ]
    del a_id


async def test_contato_existente_nao_cria_evidencia(build: Build) -> None:
    c = site_contact("vendas@a.example")
    h, rec, ctx = _um_dominio(
        build, {A_URL: (c,)}, existing={(ContactType.EMAIL, "vendas@a.example")}
    )
    res = await h.handle(ctx)
    assert handler.evidence_repo.calls == []
    assert _kinds(rec, "sp_open") == []
    dado = handler.contacts_repo.calls[0][0]
    assert dado.evidence_id is None
    assert res.counters["contacts.found"] == 1


async def test_marcas_vao_para_o_repositorio_e_para_os_contadores(build: Build) -> None:
    c1 = site_contact("joao.silva@a.example", personal=True)
    c2 = site_contact("vendas@a.example", deobfuscated=True)
    h, _, ctx = _um_dominio(build, {A_URL: (c1, c2)})
    res = await h.handle(ctx)
    por_valor = {d.normalized_value: d for d, _, _ in handler.contacts_repo.calls}
    assert por_valor["joao.silva@a.example"].looks_personal is True
    assert por_valor["vendas@a.example"].deobfuscated is True
    assert res.counters["contacts.personal"] == 1
    assert res.counters["contacts.deobfuscated"] == 1
    # as marcas também chegam ao classificador (ADR-0005)
    recebidos = {c.normalized_value: c for c in h._deps.classifier.received}
    assert recebidos["joao.silva@a.example"].looks_personal is True


async def test_suprimido_nao_classifica_nem_grava_nem_loga(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    ruim = site_contact("opt-out@a.example")
    bom = site_contact("vendas@a.example")
    h, rec, ctx = _um_dominio(build, {A_URL: (ruim, bom)}, suppressed={"opt-out@a.example"})
    caplog.set_level(logging.DEBUG)
    res = await h.handle(ctx)
    assert ("classify", "opt-out@a.example") not in rec.events
    assert all(d.normalized_value != "opt-out@a.example" for d, _, _ in handler.contacts_repo.calls)
    assert all("opt-out" not in e[1] for e in _kinds(rec, "add_evidence") if len(e) > 1)
    assert res.counters["contacts.suppressed"] == 1
    assert res.counters["contacts.found"] == 1
    texto = " ".join(
        json.dumps({k: str(v) for k, v in vars(r).items()}) + r.getMessage() for r in caplog.records
    )
    assert "opt-out" not in texto
    assert "o***" not in texto


async def test_upsert_devolve_none_conta_suprimido_e_desfaz_savepoint(build: Build) -> None:
    c = site_contact("corrida@a.example")
    ok = site_contact("vendas@a.example")
    h, rec, ctx = _um_dominio(build, {A_URL: (c, ok)}, none_for={"corrida@a.example"})
    res = await h.handle(ctx)
    assert res.counters["contacts.suppressed"] == 1
    assert res.counters["contacts.found"] == 1
    assert _kinds(rec, "sp_rollback") == [("sp_rollback",)]
    assert _kinds(rec, "sp_release") == [("sp_release",)]
    assert [e[0] for e in rec.events].count("mark_crawled") == 1


async def test_existente_suprimido_na_corrida_conta_suprimido(build: Build) -> None:
    c = site_contact("corrida@a.example")
    h, _, ctx = _um_dominio(
        build,
        {A_URL: (c,)},
        none_for={"corrida@a.example"},
        existing={(ContactType.EMAIL, "corrida@a.example")},
    )
    res = await h.handle(ctx)
    assert res.counters["contacts.suppressed"] == 1
    assert "contacts.found" not in res.counters


async def test_classificador_com_excecao_vira_unknown(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    c = site_contact("vendas@a.example")
    h, _, ctx = _um_dominio(build, {A_URL: (c,)}, boom={"vendas@a.example"})
    caplog.set_level(logging.DEBUG)
    res = await h.handle(ctx)
    dado = handler.contacts_repo.calls[0][0]
    assert dado.department is Department.UNKNOWN
    assert dado.department_confidence == 0.0
    assert dado.rule_id == "t4/classifier-error"
    assert res.counters["contacts.department.unknown"] == 1
    texto = " ".join(r.getMessage() + str(vars(r)) for r in caplog.records)
    assert "vendas@a.example" not in texto


async def test_ordem_juntar_teto_supressao(build: Build) -> None:
    # o mesmo valor em duas páginas vira um só contato (R21) e é consultado uma vez
    c1 = site_contact("vendas@a.example", url=A_URL, source=EvidenceSourceType.PAGE_TEXT)
    c2 = site_contact("vendas@a.example", url=B_URL, source=EvidenceSourceType.MAILTO)
    h, rec, ctx = _um_dominio(build, {A_URL: (c1,), B_URL: (c2,)})
    await h.handle(ctx)
    assert len(_kinds(rec, "is_suppressed")) == 1
    assert len(handler.contacts_repo.calls) == 1
    assert handler.evidence_repo.calls[0][0].source_url == B_URL  # MAILTO vence


async def test_teto_por_dominio_antes_da_supressao(build: Build) -> None:
    contatos = tuple(site_contact(f"c{i}@a.example") for i in range(52))
    h, rec, ctx = _um_dominio(build, {A_URL: contatos})
    await h.handle(ctx)
    assert len(_kinds(rec, "is_suppressed")) == 50


async def test_caracteres_de_controle_removidos_da_evidencia(build: Build) -> None:
    c = site_contact(
        "vendas@a.example", url="https://a.example/x\x00y\x1fz", excerpt="oi\x00 ve\x1fndas"
    )
    h, _, ctx = _um_dominio(build, {"https://a.example/x\x00y\x1fz": (c,)})
    await h.handle(ctx)
    ev = handler.evidence_repo.calls[0][0]
    assert ev.excerpt == "oi vendas"
    assert ev.source_url == "https://a.example/xyz"


async def test_mesmo_now_em_todas_as_chamadas(build: Build, clock: FrozenClock) -> None:
    contatos = (site_contact("a@a.example"), site_contact("b@a.example"))
    h, rec, ctx = _um_dominio(build, {A_URL: contatos})
    await h.handle(ctx)
    agora = {
        e[-1] for e in rec.events if e[0] in ("add_evidence", "upsert_contact", "mark_crawled")
    }
    assert agora == {clock.now()}


async def test_contadores_validos_e_soma_dos_departamentos(build: Build) -> None:
    contatos = (
        site_contact("a@a.example"),
        site_contact("b@a.example"),
        site_contact("+5511999990000", type=ContactType.PHONE),
    )
    classes = {
        "a@a.example": ContactClassification(department=Department.SALES, confidence=0.8),
        "b@a.example": ContactClassification(department=Department.SALES, confidence=0.8),
    }
    h, _, ctx = _um_dominio(build, {A_URL: contatos}, classes=classes)
    res = await h.handle(ctx)
    padrao = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")
    assert all(padrao.match(k) and k in COUNTER_KEYS for k in res.counters)
    assert all(v > 0 for v in res.counters.values())
    soma = sum(v for k, v in res.counters.items() if k.startswith("contacts.department."))
    assert soma == res.counters["contacts.found"] == 3
    assert res.counters["contacts.department.sales"] == 2
    assert res.counters["contacts.department.unknown"] == 1


async def test_dominio_temporario_nao_extrai_nem_grava(build: Build) -> None:
    a = target("a.example")
    c = site_contact("vendas@a.example")
    h, rec, _ = build(
        (a,),
        {"a.example": result(CrawlStatus.TEMPORARY_FAILURE, pages=(page(A_URL),))},
        extracted={A_URL: (c,)},
    )
    with pytest.raises(RetryableError):
        await h.handle(_ctx())
    assert _kinds(rec, "upsert_contact") == []
    assert _kinds(rec, "is_suppressed") == []


async def test_cancelamento_no_crawl_nao_grava_contatos(build: Build) -> None:
    a = target("a.example")
    h, rec, _ = build((a,), {"a.example": asyncio.CancelledError()})
    with pytest.raises(asyncio.CancelledError):
        await h.handle(_ctx())
    assert _kinds(rec, "upsert_contact") == []


# --- T4-41: resumo, tempo da etapa, privacidade ----------------------------------------------

_INTEIROS_R35 = (
    "home_unavailable",
    "pages_offsite_discarded",
    "contacts_new",
    "technical_discarded",
    "contacts_truncated",
    "obfuscated_skipped",
)


async def test_dois_dominios_de_40s_geram_duas_linhas_de_resumo(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """R34 (V13), R35: tempo por domínio, índice e total de elegíveis."""
    a, b = target("a.example"), target("b.example")
    h, _, _ = build((a, b), {"a.example": result(), "b.example": result()}, takes=40)
    ctx = _ctx()
    with caplog.at_level(logging.INFO):
        await h.handle(ctx)
    linhas = _log(caplog, "crawl.summary")
    assert len(linhas) == 2
    assert [r.elapsed_ms for r in linhas] == [40000, 40000]  # type: ignore[attr-defined]
    assert [r.domain_index for r in linhas] == [1, 2]  # type: ignore[attr-defined]
    assert {r.domains_eligible for r in linhas} == {2}  # type: ignore[attr-defined]
    for r, alvo in zip(linhas, (a, b), strict=True):
        assert r.domain_id == str(alvo.domain_id)  # type: ignore[attr-defined]
        assert r.job_id == str(ctx.job_id)  # type: ignore[attr-defined]
        assert r.company_id == str(ctx.company_id)  # type: ignore[attr-defined]
        assert r.crawl_status == "CRAWLED"  # type: ignore[attr-defined]
        for campo in _INTEIROS_R35:
            assert type(getattr(r, campo)) is int


async def test_resumo_traz_contadores_internos_so_no_log(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    a = target("a.example")
    novo, velho = site_contact("novo@a.example"), site_contact("velho@a.example")
    h, _, _ = build(
        (a,),
        {
            "a.example": result(
                CrawlStatus.HOME_UNAVAILABLE,
                counters={"pages_offsite_discarded": 2},
                pages=(page(A_URL),),
            )
        },
        extracted={A_URL: (novo, velho)},
        extraction_counters={
            "technical_emails_skipped": 3,
            "contacts_truncated": 4,
            "obfuscated_skipped": 5,
            "junk_skipped": 9,
        },
        existing={(ContactType.EMAIL, "velho@a.example")},
    )
    with caplog.at_level(logging.INFO):
        res = await h.handle(_ctx())
    (r,) = _log(caplog, "crawl.summary")
    assert r.home_unavailable == 1  # type: ignore[attr-defined]
    assert r.pages_offsite_discarded == 2  # type: ignore[attr-defined]
    assert r.contacts_new == 1  # type: ignore[attr-defined]
    assert r.technical_discarded == 3  # type: ignore[attr-defined]
    assert r.contacts_truncated == 4  # type: ignore[attr-defined]
    assert r.obfuscated_skipped == 5  # type: ignore[attr-defined]
    assert not hasattr(r, "junk_skipped")
    assert not any("obfuscated" in k or "truncated" in k for k in res.counters)


async def test_cancelamento_no_segundo_dominio_loga_interrompida(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """R34 (V13): 1º gravado, 2º cortado; uma linha `crawl.interrupted`; relança."""
    a, b = target("a.example"), target("b.example")
    h, rec, _ = build(
        (a, b),
        {"a.example": result(), "b.example": asyncio.CancelledError()},
        takes=40,
    )
    ctx = _ctx()
    with caplog.at_level(logging.INFO), pytest.raises(asyncio.CancelledError):
        await h.handle(ctx)
    assert [e[1] for e in _kinds(rec, "mark_crawled")] == [a.domain_id]
    (r,) = _log(caplog, "crawl.interrupted")
    assert r.domains_done == 1  # type: ignore[attr-defined]
    assert r.domains_eligible == 2  # type: ignore[attr-defined]
    assert r.domain_id == str(b.domain_id)  # type: ignore[attr-defined]
    assert r.job_id == str(ctx.job_id)  # type: ignore[attr-defined]
    assert r.company_id == str(ctx.company_id)  # type: ignore[attr-defined]
    assert r.elapsed_ms == 80000  # type: ignore[attr-defined]
    assert len(_log(caplog, "crawl.summary")) == 1


async def test_nova_execucao_nao_chama_o_crawler_do_primeiro(
    build: Build, clock: FrozenClock
) -> None:
    a, b = target("a.example"), target("b.example")
    h, _, crawler = build(
        (a, b),
        {"b.example": result()},
        crawled_at={a.domain_id: clock.now()},
    )
    await h.handle(_ctx())
    assert crawler.calls == ["b.example"]


async def test_skipped_loga_motivo_e_ids(build: Build, caplog: pytest.LogCaptureFixture) -> None:
    h, _, _ = build((), {}, confirmed=0)
    ctx = _ctx()
    with caplog.at_level(logging.INFO):
        await h.handle(ctx)
    (r,) = _log(caplog, "crawl.skipped")
    assert r.reason == "NO_CONFIRMED_DOMAIN"  # type: ignore[attr-defined]
    assert r.job_id == str(ctx.job_id)  # type: ignore[attr-defined]
    assert r.company_id == str(ctx.company_id)  # type: ignore[attr-defined]


async def test_nenhuma_linha_de_log_tem_url_caminho_trecho_ou_contato(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """R35: privacidade dos logs da etapa, inclusive nos caminhos de erro e cancelamento."""
    a, b = target("a.example"), target("b.example")
    c = site_contact("secreto@a.example", excerpt="TRECHO-SECRETO")
    t = site_contact("+5511988887777", type=ContactType.PHONE)
    h, _, _ = build(
        (a, b),
        {"a.example": result(pages=(page(A_URL),)), "b.example": asyncio.CancelledError()},
        extracted={A_URL: (c, t)},
        boom={"secreto@a.example"},
        suppressed={"+5511988887777"},
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(asyncio.CancelledError):
        await h.handle(_ctx())
    assert caplog.records
    for r in caplog.records:
        texto = json.dumps(
            {**r.__dict__, "msg": r.getMessage(), "args": None}, default=str, ensure_ascii=False
        )
        for proibido in (
            "secreto",
            "5511988887777",
            "TRECHO-SECRETO",
            "https://",
            "http://",
            A_URL,
            "/contato",
        ):
            assert proibido not in texto


async def test_contato_com_erro_de_texto_e_descartado_sozinho(
    build: Build, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ruim = site_contact("ruim@a.example", excerpt="x \ud800 ruim@a.example")
    bom = site_contact("vendas@a.example")
    h, rec, ctx = _um_dominio(build, {A_URL: (ruim, bom)})
    original = handler.evidence_repo.add_evidence

    async def add_evidence(session: Any, data: Any, *, now: Any) -> Any:
        data.excerpt.encode("utf-8")  # como evidence_content_hash
        return await original(session, data, now=now)

    monkeypatch.setattr(handler.evidence_repo, "add_evidence", add_evidence)
    caplog.set_level(logging.DEBUG)
    res = await h.handle(ctx)

    assert res.outcome is StepOutcome.DONE
    assert res.counters["contacts.found"] == 1
    assert [d.normalized_value for d, _, _ in handler.contacts_repo.calls] == ["vendas@a.example"]
    assert [e[0] for e in rec.events].count("mark_crawled") == 1
    assert "ruim@" not in " ".join(r.getMessage() + str(vars(r)) for r in caplog.records)


async def test_extract_errors_e_skipped_oversized_vao_so_ao_log(
    build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    a = target("a.example")
    h, _, _ = build(
        (a,),
        {"a.example": result(pages=(page(A_URL),))},
        extraction_counters={"extract_errors": 2, "skipped_oversized": 3},
    )
    with caplog.at_level(logging.INFO):
        res = await h.handle(_ctx())
    (r,) = _log(caplog, "crawl.summary")
    assert r.extract_errors == 2  # type: ignore[attr-defined]
    assert r.skipped_oversized == 3  # type: ignore[attr-defined]
    assert not any("extract_errors" in k or "oversized" in k for k in res.counters)


async def test_extracao_roda_fora_do_event_loop(
    build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    threads: list[int] = []

    def fake(html: str, **_: Any) -> ExtractionResult:
        threads.append(threading.get_ident())
        return ExtractionResult(contacts=(), counters={})

    a = target("a.example")
    h, _, _ = build((a,), {"a.example": result(pages=(page(A_URL),))})
    monkeypatch.setattr(handler, "extract_contacts", fake)
    await h.handle(_ctx())

    assert threads
    assert threading.get_ident() not in threads


async def test_trecho_do_sufixo_nao_vaza_o_contato_suprimido(
    build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.contact_extraction import extract_contacts as real_extract
    from app.services.crawling.crawler import CrawledPage

    html = "<html><body><p>RH: maria.rh@a.example ou rh@a.example</p></body></html>"
    pagina = CrawledPage(
        url=A_URL, kind=PageKind.HOME, html=html, fetched_at=datetime(2026, 12, 22, tzinfo=UTC)
    )
    h, rec, _ = build(
        (target("a.example"),),
        {"a.example": result(pages=(pagina,))},
        suppressed={"maria.rh@a.example"},
    )
    monkeypatch.setattr(handler, "extract_contacts", real_extract)
    res = await h.handle(_ctx())

    assert res.outcome is StepOutcome.DONE
    excertos = [e[2] for e in _kinds(rec, "add_evidence")]
    assert excertos
    assert all("maria" not in x for x in excertos)


async def test_crawl_e_extracao_de_cada_dominio_dividem_um_orcamento_de_isolamento(
    build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M3: um escopo de disjuntor por domínio, aberto antes do crawl e vigente na extração."""
    from app.providers.http import html_worker

    vistos: list[tuple[str, Any]] = []
    a, b = target("a.example"), target("b.example")
    plan: dict[str, CrawlResult | BaseException] = {
        t.fqdn: result(pages=(page(f"https://{t.fqdn}/"),)) for t in (a, b)
    }
    h, _, crawler = build((a, b), plan)

    original = crawler.crawl

    async def crawl(fqdn: str, **kw: Any) -> CrawlResult:
        budget = html_worker._budget.get()
        assert budget is not None
        vistos.append((fqdn, budget))
        return await original(fqdn, **kw)

    def extrai(html: str, *, page_url: str, **_: Any) -> ExtractionResult:
        budget = html_worker._budget.get()
        assert budget is not None
        vistos.append((page_url, budget))
        return ExtractionResult(contacts=(), counters={})

    monkeypatch.setattr(crawler, "crawl", crawl)
    monkeypatch.setattr(handler, "extract_contacts", extrai)

    await h.handle(_ctx())

    escopos = [b for _, b in vistos]
    assert escopos[0] is escopos[1]  # crawl e extração do domínio: mesmo escopo
    assert escopos[2] is escopos[3]
    assert escopos[0] is not escopos[2]  # cada domínio tem o seu
    assert html_worker._budget.get() is None  # nada vaza para fora
