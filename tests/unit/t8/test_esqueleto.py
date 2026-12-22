"""Esqueleto da T8 (plano T8-01): stubs levantam `NotImplementedError("T8: …")`.

Sem banco e sem rede: os dublês de `_dubles.py` substituem a sessão e os provedores.
"""

from __future__ import annotations

import pytest

from app.api.router import build_router, build_router_with
from app.api.services import ApiServices
from app.domain.enums import ContactType
from app.services.compliance.checker import PostgresSuppressionChecker
from app.services.export.contacts import (
    ContactExportFilters,
    ExportStats,
    iter_contact_rows,
    load_page,
)
from app.services.ingestion.importer import import_companies, import_review_decisions
from app.services.review.applier import apply_decisions
from app.services.scoring.score import score_contact
from app.worker.estimate import estimate_job
from app.worker.job_state import cancel_job
from tests.unit.t8._dubles import NOW, FakeSessionFactory, make_deps


def test_build_router_with_e_stub_levanta_com_prefixo_t8() -> None:
    with pytest.raises(NotImplementedError, match="T8: build_router_with"):
        build_router_with(make_deps(), ApiServices())


def test_build_router_continua_com_a_rota_health() -> None:
    caminhos = {getattr(rota, "path", None) for rota in build_router(make_deps()).routes}

    assert "/health" in caminhos


def test_api_services_padrao_aponta_para_as_funcoes_dos_caminhos_fixos() -> None:
    services = ApiServices()

    assert services.import_companies is import_companies
    assert services.import_review_decisions is import_review_decisions
    assert services.estimate_job is estimate_job
    assert services.cancel_job is cancel_job
    assert services.score_contact is score_contact


async def test_apply_decisions_e_stub_levanta_com_prefixo_t8() -> None:
    with pytest.raises(NotImplementedError, match="T8: apply_decisions"):
        await apply_decisions(None, (), now=NOW)  # type: ignore[arg-type]


async def test_load_page_e_stub_levanta_com_prefixo_t8() -> None:
    with pytest.raises(NotImplementedError, match="T8: load_page"):
        await load_page(
            None,  # type: ignore[arg-type]
            ContactExportFilters(),
            after_cnpj=None,
            page_size=10,
        )


def test_iter_contact_rows_e_stub_levanta_na_chamada_com_prefixo_t8() -> None:
    with pytest.raises(NotImplementedError, match="T8: iter_contact_rows"):
        iter_contact_rows(
            FakeSessionFactory(),  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            lambda _data: 0,
            make_deps().clock,
            ContactExportFilters(),
            ExportStats(),
            page_size=10,
        )


async def test_checker_is_suppressed_e_stub_levanta_com_prefixo_t8() -> None:
    checker = PostgresSuppressionChecker(FakeSessionFactory(), pepper=b"pepper-de-teste")  # type: ignore[arg-type]

    with pytest.raises(NotImplementedError, match="T8: is_suppressed"):
        await checker.is_suppressed(ContactType.EMAIL, "contato@empresa.example")


async def test_checker_filter_suppressed_e_stub_levanta_com_prefixo_t8() -> None:
    checker = PostgresSuppressionChecker(FakeSessionFactory(), pepper=b"pepper-de-teste")  # type: ignore[arg-type]

    with pytest.raises(NotImplementedError, match="T8: filter_suppressed"):
        await checker.filter_suppressed([(ContactType.EMAIL, "contato@empresa.example")])


def test_filtros_de_exportacao_tem_os_padroes_da_spec() -> None:
    filtros = ContactExportFilters()

    assert filtros.import_id is None
    assert filtros.types is None
    assert filtros.departments is None
    assert filtros.min_score == 0
    assert filtros.include_invalid is False
    assert filtros.origins is None
    assert filtros.include_personal is True


def test_estatisticas_de_exportacao_comecam_zeradas() -> None:
    stats = ExportStats()

    assert stats.rows == 0
    assert stats.excluded == {}
