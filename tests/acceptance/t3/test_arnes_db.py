"""Arnês da T3 (plano T3-02): dublês, `register_site` e consultas auxiliares (testes [db])."""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.core.clock import FrozenClock
from app.core.errors import BudgetExceededError
from app.domain.constants import OPERATION_SEARCH
from app.domain.deps import Deps
from app.domain.enums import (
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    FetchStatus,
    Step,
)
from app.providers.fakes import FakePageFetcher
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyDomainRow, CompanyRow
from app.repositories.types import LinkProposal
from app.services.domain_discovery.free_handler import DomainFreeHandler
from app.services.domain_discovery.paid_handler import DomainPaidHandler
from tests.acceptance.t3.conftest import (
    NamedSearch,
    SwitchMatcher,
    T3World,
    TimedFetcher,
    is_test_free_email,
)
from tests.conftest import TEST_NOW, Fakes
from tests.fixtures.t3.banco import domain_row, links_of, pick_link
from tests.fixtures.t3.sites import register_site


def test_timed_fetcher_avanca_o_relogio_so_na_home(
    run: Callable[..., Any], fakes: Fakes, clock: FrozenClock, t3: T3World
) -> None:
    t3.seconds_per_home = 100
    fetcher = TimedFetcher(fakes.fetcher, clock, t3)
    antes = clock.now()

    run(fetcher.fetch("https://empresa.example/"))
    assert clock.now() - antes == timedelta(seconds=100)
    run(fetcher.fetch("https://empresa.example"))
    assert clock.now() - antes == timedelta(seconds=200)
    run(fetcher.fetch("https://empresa.example/contato"))
    assert clock.now() - antes == timedelta(seconds=200)
    assert fakes.fetcher.calls == [
        "https://empresa.example/",
        "https://empresa.example",
        "https://empresa.example/contato",
    ]


def test_fixture_deps_embrulha_fetcher_busca_e_matcher(deps: Deps, t3: T3World) -> None:
    assert isinstance(deps.fetcher, TimedFetcher)
    assert deps.search is t3.search
    assert deps.matcher is t3.matcher


def test_busca_e_matcher_tem_os_nomes_dos_provedores_pagos(fakes: Fakes) -> None:
    assert NamedSearch(fakes.search).name == "brave"
    assert SwitchMatcher(fakes.matcher).name == "openai"


def test_orcamento_zerado_nega_a_reserva_da_busca(
    run: Callable[..., Any], deps: Deps, fakes: Fakes, t3: T3World
) -> None:
    fakes.budget.set_limit(Decimal("0"))

    async def reserva() -> None:
        async with deps.budget.charge(
            job_id=None, provider=t3.search.name, operation=OPERATION_SEARCH
        ):
            pytest.fail("a reserva devia ser negada")

    with pytest.raises(BudgetExceededError):
        run(reserva())
    assert fakes.budget.denied == [("brave", OPERATION_SEARCH, 1)]


def test_busca_anota_a_reserva_vigente_e_delega(
    run: Callable[..., Any], deps: Deps, fakes: Fakes, t3: T3World
) -> None:
    async def busca() -> None:
        async with deps.budget.charge(
            job_id=None, provider=t3.search.name, operation=OPERATION_SEARCH
        ) as charge:
            await deps.search.search("empresa exemplo", limit=3)
            assert t3.search.charge_at_call == [charge]

    run(busca())
    assert fakes.search.calls == [("empresa exemplo", 3)]


def test_matcher_alternavel_delega_ao_alvo_e_registra_chamadas(
    run: Callable[..., Any], fakes: Fakes
) -> None:
    class Alvo:
        name = "alvo"

        def __init__(self) -> None:
            self.chamadas = 0

        async def match(self, company: Any, candidates: Any) -> list[Any]:
            self.chamadas += 1
            return []

    matcher = SwitchMatcher(fakes.matcher)
    alvo = Alvo()
    matcher.target = alvo

    assert run(matcher.match(None, [])) == []  # type: ignore[arg-type]
    assert alvo.chamadas == 1
    assert len(matcher.calls) == 1
    assert fakes.matcher.calls == []


def test_register_site_troca_host_e_registra_paginas(
    tmp_path: Path, run: Callable[..., Any]
) -> None:
    pasta = tmp_path / "meu_site"
    pasta.mkdir()
    (pasta / "home.html").write_text("<title>{{host}}</title>", encoding="utf-8")
    (pasta / "contato.html").write_text("<p>Fale com {{host}}</p>", encoding="utf-8")
    fetcher = FakePageFetcher()

    register_site(fetcher, "empresa.example", "meu_site", root=tmp_path)

    home = run(fetcher.fetch("https://empresa.example/"))
    contato = run(fetcher.fetch("https://empresa.example/contato"))
    sobre = run(fetcher.fetch("https://empresa.example/sobre"))
    assert (home.status, home.text) == (FetchStatus.OK, "<title>empresa.example</title>")
    assert contato.text == "<p>Fale com empresa.example</p>"
    assert sobre.status is not FetchStatus.OK
    assert not home.needs_js


def test_register_site_em_http_e_precisa_js(tmp_path: Path, run: Callable[..., Any]) -> None:
    pasta = tmp_path / "precisa_js"
    pasta.mkdir()
    (pasta / "home.html").write_text("<div id=app></div>", encoding="utf-8")
    fetcher = FakePageFetcher()

    register_site(fetcher, "empresa.example", "precisa_js", scheme="http", root=tmp_path)

    assert run(fetcher.fetch("http://empresa.example/")).needs_js
    assert run(fetcher.fetch("https://empresa.example/")).status is not FetchStatus.OK


def test_register_site_sem_home_falha(tmp_path: Path) -> None:
    (tmp_path / "vazio").mkdir()
    with pytest.raises(FileNotFoundError):
        register_site(FakePageFetcher(), "empresa.example", "vazio", root=tmp_path)


def test_pick_link_prefere_website() -> None:
    def linha(kind: DomainLinkKind) -> CompanyDomainRow:
        return CompanyDomainRow(id=uuid.uuid4(), kind=kind)

    email, website = linha(DomainLinkKind.EMAIL), linha(DomainLinkKind.WEBSITE)

    assert pick_link([email, website]) is website
    assert pick_link([email]) is email
    assert pick_link([]) is None


def test_links_of_e_domain_row_leem_o_que_foi_gravado(
    run: Callable[..., Any], db_session: Any, make_company: Callable[..., CompanyRow]
) -> None:
    empresa_id = make_company(name="Empresa Exemplo Ltda").id
    dominio = run(domains_repo.get_or_create_domain(db_session, "empresa.example"))
    dominio_id = dominio.id
    for kind in (DomainLinkKind.EMAIL, DomainLinkKind.WEBSITE):
        proposta = LinkProposal(
            company_id=empresa_id,
            domain_id=dominio_id,
            kind=kind,
            source=DomainSource.INFORMED,
        )
        run(links_repo.propose_link(db_session, proposta, now=TEST_NOW))

    links = run(links_of(db_session, empresa_id, "empresa.example"))

    assert {link.kind for link in links} == {DomainLinkKind.EMAIL, DomainLinkKind.WEBSITE}
    assert all(link.status is DomainLinkStatus.CANDIDATE for link in links)
    assert pick_link(links) in links
    assert pick_link(links).kind is DomainLinkKind.WEBSITE  # type: ignore[union-attr]
    assert run(links_of(db_session, empresa_id, "outro.example")) == []
    assert run(domain_row(db_session, "empresa.example")).id == dominio_id
    assert run(domain_row(db_session, "outro.example")) is None


def test_handlers_do_arnes_sao_os_da_t3(handlers: dict[Step, Any]) -> None:
    assert isinstance(handlers[Step.DOMAIN_FREE], DomainFreeHandler)
    assert isinstance(handlers[Step.DOMAIN_PAID], DomainPaidHandler)
    assert is_test_free_email("correio-gratis.example")
    assert not is_test_free_email("empresa.example")


def test_deps_do_arnes_mantem_o_resto_da_fase_0(deps: Deps, fakes: Fakes) -> None:
    assert dataclasses.replace(deps).dns is fakes.dns
