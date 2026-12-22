"""Steps de `etapa_contacts.feature` (spec 04 §7.4; plano T4-21 e T4-22).

Execução **direta** do handler (sem `job_items`), com o `SafeHttpFetcher` real sobre a rede
falsa, o Postgres de teste e os repositórios reais. Esta fixture sobrescreve, só neste módulo,
`deps` (relógio quieto no fetcher e sessões serializadas: DP2 e DP3) e `handlers` (invólucro que
marca o início da execução e absorve o cancelamento: DP4).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import AppError
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    PageKind,
    SharedReason,
    Step,
    StepOutcome,
    SuppressionReason,
)
from app.domain.models import (
    ContactClassification,
    FetchedPage,
    JobOptions,
    StepContext,
    StepResult,
)
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import suppression as suppression_repo
from app.repositories.models import ContactRow, DomainRow, EvidenceRow
from app.repositories.types import ContactUpsert, LinkDecision
from app.services.crawling.handler import ContactsStepHandler
from app.wiring import build_handlers
from tests.acceptance.conftest import ScenarioState, propose_candidate
from tests.acceptance.t4.conftest import T4World
from tests.conftest import Fakes
from tests.fixtures.t4 import banco
from tests.fixtures.t4.concorrencia import QuietSleepClock, SerializedSessions

scenarios("t4/etapa_contacts.feature")

EXCERPT_MAX = 160


# --- Estado e arnês ---------------------------------------------------------------------


@dataclass
class EtapaState:
    """Estado do cenário que a `T4World` e a `ScenarioState` não guardam."""

    interrupcoes: set[str] = field(default_factory=set)
    cancelled: bool = False
    results: list[StepResult | None] = field(default_factory=list)
    errors: list[AppError | None] = field(default_factory=list)
    log_mark: int = 0
    foto_contatos: dict[str, int] = field(default_factory=dict)
    foto_evidencias: dict[str, int] = field(default_factory=dict)


@pytest.fixture
def etapa() -> EtapaState:
    return EtapaState()


@pytest.fixture(autouse=True)
def _relogio_quieto(t4: T4World, clock: FrozenClock) -> None:
    """O fetcher da etapa dorme sem avançar o relógio (DP3); vale antes de `t4.fetcher()`."""
    t4.fetcher_clock = QuietSleepClock(clock)  # type: ignore[assignment]


class _FetcherDoMundo:
    """`PageFetcher` da etapa: delega ao fetcher real de `t4` e aplica a interrupção armada."""

    def __init__(self, t4: T4World, etapa: EtapaState) -> None:
        self._t4 = t4
        self._etapa = etapa

    async def fetch(self, url: str) -> FetchedPage:
        partes = urlsplit(url)
        host = (partes.hostname or "").removeprefix("www.")
        if host in self._etapa.interrupcoes and partes.path not in ("", "/"):
            raise asyncio.CancelledError
        return await self._t4.fetcher().fetch(url)


@pytest.fixture
def deps(deps: Deps, t4: T4World, etapa: EtapaState, _relogio_quieto: None) -> Deps:
    return dataclasses.replace(
        deps,
        fetcher=_FetcherDoMundo(t4, etapa),
        session_factory=SerializedSessions(deps.session_factory),  # type: ignore[arg-type]
    )


async def _foto(factory: Callable[[], Any]) -> tuple[dict[str, int], dict[str, int]]:
    async with factory() as session:
        contatos = (
            await session.execute(
                select(DomainRow.fqdn, func.count())
                .select_from(ContactRow)
                .join(DomainRow, DomainRow.id == ContactRow.domain_id)
                .group_by(DomainRow.fqdn)
            )
        ).all()
        evidencias = (
            await session.execute(
                select(DomainRow.fqdn, func.count())
                .select_from(EvidenceRow)
                .join(DomainRow, DomainRow.id == EvidenceRow.domain_id)
                .group_by(DomainRow.fqdn)
            )
        ).all()
    return (dict(contatos), dict(evidencias))


class _HandlerComMarca:
    """Invólucro do handler real: marca o início, tira a foto e absorve o cancelamento."""

    step = Step.CONTACTS

    def __init__(
        self,
        real: StepHandler,
        deps: Deps,
        t4: T4World,
        etapa: EtapaState,
        log_lines: list[str],
    ) -> None:
        self._real = real
        self._deps = deps
        self._t4 = t4
        self._etapa = etapa
        self._log_lines = log_lines

    async def handle(self, ctx: StepContext) -> StepResult | None:
        self._t4.mark = len(self._t4.net.sent)
        self._etapa.log_mark = len(self._log_lines)
        foto = await _foto(self._deps.session_factory)
        self._etapa.foto_contatos, self._etapa.foto_evidencias = foto
        try:
            return await self._real.handle(ctx)
        except asyncio.CancelledError:
            if not self._etapa.interrupcoes:
                raise
            self._etapa.cancelled = True
            return None


@pytest.fixture
def handlers(
    deps: Deps, t4: T4World, etapa: EtapaState, log_lines: list[str]
) -> dict[Step, StepHandler]:
    todos = build_handlers(deps)
    todos[Step.CONTACTS] = _HandlerComMarca(  # type: ignore[assignment]
        ContactsStepHandler(deps), deps, t4, etapa, log_lines
    )
    return todos


# --- Execução direta --------------------------------------------------------------------


def _contexto(ctx: ScenarioState, nome: str, tentativa: int) -> StepContext:
    return StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=ctx.companies[nome],
        step=Step.CONTACTS,
        options=JobOptions(),
        attempt=tentativa,
    )


async def _roda(
    handler: StepHandler, contexto: StepContext
) -> tuple[StepResult | None, AppError | None]:
    try:
        return await handler.handle(contexto), None
    except AppError as error:
        return None, error


def _executa(
    ctx: ScenarioState,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
    nome: str,
    tentativa: int = 1,
) -> None:
    run(db_session.flush())
    ctx.result, ctx.error = run(_roda(handlers[Step.CONTACTS], _contexto(ctx, nome, tentativa)))


# --- Dado -------------------------------------------------------------------------------


@given(parsers.re(r'o relógio falso marca "(?P<iso>[^"]*)"$'))
def _dado_relogio_falso_marca(iso: str, clock: FrozenClock) -> None:
    clock.set(datetime.fromisoformat(iso))


@given(parsers.re(r"o relógio falso avançou (?P<n>\d+) dias$"))
def _dado_relogio_avancou(n: str, clock: FrozenClock) -> None:
    clock.advance(timedelta(days=int(n)))


def _liga(
    ctx: ScenarioState,
    nome: str,
    fqdn: str,
    status: str,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    """Vínculo `status` da empresa com o domínio (proposta + decisão + recálculo)."""
    now = clock.now()
    propose_candidate(ctx, nome, fqdn, DomainSource.INFORMED.value, db_session, run)
    if status != DomainLinkStatus.CANDIDATE.value:
        domain = run(domains_repo.get_or_create_domain(db_session, fqdn))
        # CONFIRMED é decisão humana: `mark_shared` só rebaixa vínculo confirmado não humano
        autor = DecidedBy.HUMAN if status == DomainLinkStatus.CONFIRMED.value else DecidedBy.RULE
        decision = LinkDecision(
            company_id=ctx.companies[nome],
            domain_id=domain.id,
            kind=DomainLinkKind.WEBSITE,
            source=DomainSource.INFORMED,
            status=DomainLinkStatus(status),
            decided_by=autor,
        )
        assert run(links_repo.decide_link(db_session, decision, now=now)), "preparação inválida"
        run(links_repo.recompute_company_domain_state(db_session, ctx.companies[nome], now=now))
    run(db_session.flush())


@given(
    parsers.re(
        r'uma empresa ativa "(?P<nome>[^"]*)" com vínculo (?P<status>[A-Z_]+) '
        r'ao domínio "(?P<fqdn>[^"]*)"$'
    )
)
def _dado_empresa_ativa(
    nome: str,
    status: str,
    fqdn: str,
    ctx: ScenarioState,
    make_company: Callable[..., Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    row = make_company(name=nome)
    ctx.companies[nome] = row.id
    ctx.cnpjs[nome] = row.cnpj
    run(companies_repo.set_eligibility(db_session, row.id, Eligibility.ELIGIBLE, now=clock.now()))
    _liga(ctx, nome, fqdn, status, db_session, run, clock)


@given(
    parsers.re(
        r'a empresa "(?P<nome>[^"]*)" tem também vínculo CONFIRMED ao domínio "(?P<fqdn>[^"]*)"$'
    )
)
def _dado_vinculo_tambem(
    nome: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _liga(ctx, nome, fqdn, "CONFIRMED", db_session, run, clock)


@given(parsers.re(r'a etapa CONTACTS já rodou para a empresa "(?P<nome>[^"]*)"$'))
def _dado_etapa_ja_rodou(
    nome: str,
    ctx: ScenarioState,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _executa(ctx, handlers, db_session, run, nome)
    assert ctx.error is None, "a preparação da etapa falhou"
    assert ctx.result is not None
    assert ctx.result.outcome in (StepOutcome.DONE, StepOutcome.SKIPPED)


@given(
    parsers.re(
        r'o crawl do domínio "(?P<fqdn>[^"]*)" é interrompido por cancelamento depois da home$'
    )
)
def _dado_crawl_interrompido(fqdn: str, etapa: EtapaState) -> None:
    etapa.interrupcoes.add(fqdn)


@given(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" está marcado como compartilhado$'))
def _dado_dominio_compartilhado(
    fqdn: str, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    domain = run(domains_repo.get_or_create_domain(db_session, fqdn))
    run(domains_repo.mark_shared(db_session, domain.id, SharedReason.MANUAL, now=clock.now()))
    run(db_session.flush())


@given(parsers.re(r'o (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)" está na lista de supressão$'))
def _dado_suprimido(
    tipo: str,
    valor: str,
    fakes: Fakes,
    t4: T4World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    tipo_contato = ContactType[tipo]
    run(
        suppression_repo.add_suppression(
            db_session,
            contact_type=tipo_contato,
            normalized_value=valor,
            reason=SuppressionReason.OPPOSITION,
            pepper=t4.settings.pepper,
            now=clock.now(),
        )
    )
    fakes.suppression.suppress(tipo_contato, valor)
    run(db_session.flush())


@given(
    parsers.re(
        r"o classificador falso responde (?P<dep>[A-Z_]+) com confiança (?P<conf>[\d.]+) "
        r'e regra "(?P<regra>[^"]*)" para "(?P<valor>[^"]*)"$'
    )
)
def _dado_classificador_responde(dep: str, conf: str, regra: str, valor: str, fakes: Fakes) -> None:
    fakes.classifier.set_classification(
        valor,
        ContactClassification(department=Department[dep], confidence=float(conf), rule_id=regra),
    )


@given("o classificador falso responde UNKNOWN para todo contato")
def _dado_classificador_unknown() -> None:
    """Nada a fazer: UNKNOWN é a resposta padrão do `FakeContactClassifier`."""


@given(
    parsers.re(
        r'a empresa "(?P<nome>[^"]*)" tem o contato importado '
        r'(?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)"$'
    )
)
def _dado_contato_importado(
    nome: str,
    tipo: str,
    valor: str,
    ctx: ScenarioState,
    t4: T4World,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    data = ContactUpsert(
        type=ContactType[tipo],
        normalized_value=valor,
        origin=ContactOrigin.IMPORT,
        company_id=ctx.companies[nome],
    )
    run(contacts_repo.upsert_contact(db_session, data, pepper=t4.settings.pepper, now=clock.now()))
    run(db_session.flush())


# --- Quando -----------------------------------------------------------------------------


@when(
    parsers.re(r'a etapa CONTACTS roda para a empresa "(?P<nome>[^"]*)" na tentativa (?P<n>\d+)$')
)
def _quando_roda_na_tentativa(
    nome: str,
    n: str,
    ctx: ScenarioState,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    _executa(ctx, handlers, db_session, run, nome, int(n))


@when(
    parsers.re(r'a etapa CONTACTS roda de novo para a empresa "(?P<nome>[^"]*)" sem interrupção$')
)
def _quando_roda_de_novo(
    nome: str,
    ctx: ScenarioState,
    etapa: EtapaState,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    etapa.interrupcoes.clear()
    etapa.cancelled = False
    _executa(ctx, handlers, db_session, run, nome)


@when(
    parsers.re(
        r'a etapa CONTACTS roda ao mesmo tempo para as empresas "(?P<a>[^"]*)" e "(?P<b>[^"]*)"$'
    )
)
def _quando_roda_ao_mesmo_tempo(
    a: str,
    b: str,
    ctx: ScenarioState,
    etapa: EtapaState,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    run(db_session.flush())

    async def ambas() -> list[tuple[StepResult | None, AppError | None]]:
        handler = handlers[Step.CONTACTS]
        # as duas terminam antes de qualquer erro subir: nenhuma fica rodando durante o teardown
        saidas = await asyncio.gather(
            _roda(handler, _contexto(ctx, a, 1)),
            _roda(handler, _contexto(ctx, b, 1)),
            return_exceptions=True,
        )
        for saida in saidas:
            if isinstance(saida, BaseException):
                raise saida
        return [s for s in saidas if not isinstance(s, BaseException)]

    saidas = run(ambas())
    etapa.results = [resultado for resultado, _ in saidas]
    etapa.errors = [erro for _, erro in saidas]


# --- Então: resultado da etapa ----------------------------------------------------------


def _eventos(log_lines: list[str], desde: int = 0) -> Iterator[dict[str, Any]]:
    for linha in log_lines[desde:]:
        try:
            registro = json.loads(linha)
        except ValueError:
            continue
        if isinstance(registro, dict):
            yield registro


def _resultado(ctx: ScenarioState) -> StepResult:
    assert ctx.result is not None, f"a etapa não devolveu resultado (erro: {ctx.error!r})"
    return ctx.result


@then(parsers.re(r"a etapa termina (?P<outcome>DONE|SKIPPED)$"))
def _entao_etapa_termina(outcome: str, ctx: ScenarioState) -> None:
    assert _resultado(ctx).outcome == StepOutcome[outcome]


@then(parsers.re(r"a etapa termina SKIPPED pelo motivo (?P<motivo>[A-Z_]+)$"))
def _entao_etapa_termina_skipped_motivo(
    motivo: str, ctx: ScenarioState, etapa: EtapaState, log_lines: list[str]
) -> None:
    assert _resultado(ctx).outcome == StepOutcome.SKIPPED
    motivos = [
        e.get("reason")
        for e in _eventos(log_lines, etapa.log_mark)
        if e.get("event") == "crawl.skipped"
    ]
    assert motivo in motivos, f"motivos registrados: {motivos}"


@then("uma etapa termina DONE e a outra termina SKIPPED")
def _entao_uma_done_outra_skipped(etapa: EtapaState) -> None:
    assert etapa.errors, "a etapa não rodou"
    assert all(e is None for e in etapa.errors), etapa.errors
    resultados = sorted(r.outcome.value for r in etapa.results if r is not None)
    assert resultados == [StepOutcome.DONE.value, StepOutcome.SKIPPED.value]


@then(parsers.re(r"a etapa falha de forma retentável com o código (?P<codigo>[A-Z_]+)$"))
def _entao_falha_retentavel(codigo: str, ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, AppError), f"resultado: {ctx.result!r}"
    assert ctx.error.retryable is True
    assert ctx.error.code == codigo


# --- Então: domínio ---------------------------------------------------------------------


def _dominio(db_session: AsyncSession, run: Callable[..., Any], fqdn: str) -> DomainRow:
    row = run(banco.dominio(db_session, fqdn))
    assert row is not None, f"domínio {fqdn} não existe"
    return row  # type: ignore[no-any-return]


@then(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" tem crawled_at "(?P<iso>[^"]*)"$'))
def _entao_crawled_at_igual(
    fqdn: str, iso: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _dominio(db_session, run, fqdn).crawled_at == datetime.fromisoformat(iso)


@then(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" tem crawled_at preenchido$'))
def _entao_crawled_at_preenchido(
    fqdn: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _dominio(db_session, run, fqdn).crawled_at is not None


@then(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" continua sem crawled_at$'))
def _entao_sem_crawled_at(fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _dominio(db_session, run, fqdn).crawled_at is None


@then(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" tem needs_js verdadeiro$'))
def _entao_needs_js(fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _dominio(db_session, run, fqdn).needs_js is True


# --- Então: contatos --------------------------------------------------------------------


def _contato_guardado(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> ContactRow:
    assert "contato" in ctx.extra, "nenhum contato foi achado por um step anterior"
    return run(banco.contato_por_id(db_session, ctx.extra["contato"]))  # type: ignore[no-any-return]


@then(
    parsers.re(
        r'existe o contato (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)" com origem SITE '
        r'ligado ao domínio "(?P<fqdn>[^"]*)"$'
    )
)
def _entao_existe_contato_do_site(
    tipo: str,
    valor: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    dominio = _dominio(db_session, run, fqdn)
    row = run(banco.contato(db_session, ContactType[tipo], valor, domain_id=dominio.id))
    assert row is not None, f"o contato {tipo} não foi gravado para {fqdn}"
    assert row.origin == ContactOrigin.SITE
    ctx.extra["contato"] = row.id


@then("esse contato não tem company_id")
def _entao_contato_sem_empresa(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _contato_guardado(ctx, db_session, run).company_id is None


@then(
    parsers.re(
        r'esse contato tem evidência com source_url "(?P<url>[^"]*)" '
        r'e captured_at "(?P<iso>[^"]*)"$'
    )
)
def _entao_contato_evidencia(
    url: str, iso: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    evidencia = run(banco.evidencia_do_contato(db_session, ctx.extra["contato"]))
    assert evidencia is not None, "o contato não tem evidência"
    assert evidencia.source_url == url
    assert evidencia.captured_at == datetime.fromisoformat(iso)


@then("esse contato tem value_hash preenchido")
def _entao_contato_hash(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _contato_guardado(ctx, db_session, run).value_hash


@then(parsers.re(r"esse contato tem looks_personal (?P<v>verdadeiro|falso)$"))
def _entao_contato_looks_personal(
    v: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _contato_guardado(ctx, db_session, run).looks_personal is (v == "verdadeiro")


@then(parsers.re(r"esse contato tem deobfuscated (?P<v>verdadeiro|falso)$"))
def _entao_contato_deobfuscated(
    v: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _contato_guardado(ctx, db_session, run).deobfuscated is (v == "verdadeiro")


@then(parsers.re(r'esse contato manteve first_seen_at "(?P<iso>[^"]*)"$'))
def _entao_contato_first_seen(
    iso: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _contato_guardado(ctx, db_session, run).first_seen_at == datetime.fromisoformat(iso)


@then("esse contato tem last_seen_at posterior a first_seen_at")
def _entao_contato_last_seen(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    row = _contato_guardado(ctx, db_session, run)
    assert row.last_seen_at > row.first_seen_at


@then(
    parsers.re(
        r'o contato (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)" do domínio "(?P<fqdn>[^"]*)" '
        r"existe (?P<n>\d+) vez$"
    )
)
def _entao_contato_existe_n_vezes(
    tipo: str,
    valor: str,
    fqdn: str,
    n: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    dominio_id = _dominio(db_session, run, fqdn).id
    linhas = [
        c
        for c in run(banco.contatos_do_valor(db_session, ContactType[tipo], valor))
        if c.domain_id == dominio_id
    ]
    assert len(linhas) == int(n)
    if linhas:
        ctx.extra["contato"] = linhas[0].id


@then(parsers.re(r'não existe contato (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)"$'))
def _entao_nao_existe_contato(
    tipo: str, valor: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert run(banco.contatos_do_valor(db_session, ContactType[tipo], valor)) == []


@then(
    parsers.re(
        r'existe 1 contato (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)" com origem IMPORT '
        r'ligado à empresa "(?P<nome>[^"]*)"$'
    )
)
def _entao_um_contato_importado(
    tipo: str,
    valor: str,
    nome: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    linhas = [
        c
        for c in run(banco.contatos_do_valor(db_session, ContactType[tipo], valor))
        if c.company_id == ctx.companies[nome] and c.origin == ContactOrigin.IMPORT
    ]
    assert len(linhas) == 1


@then(
    parsers.re(
        r'existe 1 contato (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)" com origem SITE '
        r'ligado ao domínio "(?P<fqdn>[^"]*)"$'
    )
)
def _entao_um_contato_do_site(
    tipo: str, valor: str, fqdn: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    dominio_id = _dominio(db_session, run, fqdn).id
    linhas = [
        c
        for c in run(banco.contatos_do_valor(db_session, ContactType[tipo], valor))
        if c.domain_id == dominio_id and c.origin == ContactOrigin.SITE
    ]
    assert len(linhas) == 1


@then(
    parsers.re(
        r'o contato (?P<tipo>EMAIL|PHONE) "(?P<valor>[^"]*)" tem departamento (?P<dep>[A-Z_]+), '
        r'confiança (?P<conf>[\d.]+) e rule_id "(?P<regra>[^"]*)"$'
    )
)
def _entao_contato_classificado(
    tipo: str,
    valor: str,
    dep: str,
    conf: str,
    regra: str,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    linhas = [
        c
        for c in run(banco.contatos_do_valor(db_session, ContactType[tipo], valor))
        if c.origin == ContactOrigin.SITE
    ]
    assert len(linhas) == 1, "o contato do site não foi gravado"
    row = linhas[0]
    assert row.department == Department[dep]
    assert row.department_confidence is not None
    assert float(row.department_confidence) == pytest.approx(float(conf))
    assert row.rule_id == regra


@then("nenhum contato foi gravado")
def _entao_nenhum_contato(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert run(banco.contatos_site(db_session)) == []


@then(
    parsers.re(
        r'a quantidade de contatos do domínio "(?P<fqdn>[^"]*)" não mudou$',
    )
)
def _entao_contatos_nao_mudaram(
    fqdn: str, etapa: EtapaState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert run(banco.conta_contatos(db_session, fqdn)) == etapa.foto_contatos.get(fqdn, 0)


@then(
    parsers.re(
        r'a quantidade de evidências do domínio "(?P<fqdn>[^"]*)" não mudou$',
    )
)
def _entao_evidencias_nao_mudaram(
    fqdn: str, etapa: EtapaState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert run(banco.conta_evidencias(db_session, fqdn)) == etapa.foto_evidencias.get(fqdn, 0)


# --- Então: privacidade e custo ---------------------------------------------------------


@then(parsers.re(r'nenhuma evidência contém "(?P<texto>[^"]*)"$'))
def _entao_nenhuma_evidencia_contem(
    texto: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    for evidencia in run(banco.evidencias(db_session)):
        assert texto not in evidencia.excerpt
        assert texto not in evidencia.source_url


@then("todo excerpt de evidência tem no máximo 160 caracteres")
def _entao_excerpt_curto(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    evidencias = run(banco.evidencias(db_session))
    assert evidencias, "nenhuma evidência foi gravada: o cenário não prova nada"
    assert all(len(e.excerpt) <= EXCERPT_MAX for e in evidencias)


@then(parsers.re(r'nenhuma linha de nenhuma tabela contém "(?P<texto>[^"]*)"$'))
def _entao_nenhuma_linha_contem(
    texto: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert texto not in run(banco.todo_texto(db_session))


@then("nenhuma linha foi criada em provider_usage")
def _entao_sem_provider_usage(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert run(banco.conta_provider_usage(db_session)) == 0


# --- Então: rede ------------------------------------------------------------------------


@then("nenhuma requisição HTTP foi feita nesta execução")
def _entao_sem_requisicao_nesta_execucao(t4: T4World) -> None:
    assert t4.net.sent[t4.mark :] == []


@then(parsers.re(r'nenhuma requisição HTTP foi feita para "(?P<host>[^"]*)" nesta execução$'))
def _entao_sem_requisicao_ao_host(host: str, t4: T4World) -> None:
    assert [s for s in t4.net.sent[t4.mark :] if s.host in (host, f"www.{host}")] == []


# --- Então: contadores, classificador e log ---------------------------------------------


@then(parsers.re(r"o contador do job (?P<chave>[\w.]+) vale (?P<n>\d+)$"))
def _entao_contador_vale(chave: str, n: str, ctx: ScenarioState) -> None:
    assert _resultado(ctx).counters.get(chave, 0) == int(n)


@then("o contador do job contacts.department.unknown é igual ao número de contatos gravados")
def _entao_contador_unknown(ctx: ScenarioState) -> None:
    counters = _resultado(ctx).counters
    unknown = counters.get("contacts.department.unknown", 0)
    assert unknown > 0
    assert unknown == counters.get("contacts.found", 0)


@then(
    parsers.re(r'o classificador falso recebeu "(?P<valor>[^"]*)" com looks_personal verdadeiro$')
)
def _entao_classificador_looks_personal(valor: str, fakes: Fakes) -> None:
    chamadas = [c for c in fakes.classifier.calls if c.normalized_value == valor]
    assert chamadas, "o classificador não recebeu o contato"
    assert all(c.looks_personal is True for c in chamadas)


@then(
    parsers.re(
        r"o classificador falso recebeu a categoria de página (?P<cat>[A-Z_]+) "
        r'para "(?P<valor>[^"]*)"$'
    )
)
def _entao_classificador_categoria(cat: str, valor: str, fakes: Fakes) -> None:
    chamadas = [c for c in fakes.classifier.calls if c.normalized_value == valor]
    assert chamadas, "o classificador não recebeu o contato"
    assert any(c.page_kind == PageKind[cat] for c in chamadas)


@then(parsers.re(r'o log registra o evento "(?P<evento>[^"]*)"$'))
def _entao_log_registra(evento: str, etapa: EtapaState, log_lines: list[str]) -> None:
    assert any(e.get("event") == evento for e in _eventos(log_lines, etapa.log_mark))


@then(
    parsers.re(
        r'o log registra o evento "crawl.interrupted" com (?P<a>\d+) de (?P<b>\d+) '
        r"domínios concluídos$"
    )
)
def _entao_log_interrompido(a: str, b: str, etapa: EtapaState, log_lines: list[str]) -> None:
    achados = [
        e for e in _eventos(log_lines, etapa.log_mark) if e.get("event") == "crawl.interrupted"
    ]
    assert achados, "nenhuma linha crawl.interrupted"
    assert any(
        e.get("domains_done") == int(a) and e.get("domains_eligible") == int(b) for e in achados
    )
